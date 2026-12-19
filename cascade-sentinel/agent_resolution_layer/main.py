"""
Agent Resolution Layer
(PDD Section 2 -- Cascade Data Sentinel, Phase 2 Slice 3)

Polls lineage_incident_log for incidents that don't yet have a matching
row in agent_recommendations (SQL anti-join, no in-memory watermark
needed -- robust across restarts), and for each one runs a single
tool-calling agent (LangChain 1.x's create_agent) with two tools --
deterministic ClickHouse metrics query and semantic Qdrant runbook
search -- whose final answer is coerced into the fixed-schema
Recommendation below via response_format. This is a tool-calling loop,
not open-ended generation: the LLM only ever sees the two tools' outputs
and must answer in that schema.

No execution path exists here. requires_approval is hardcoded to 1 in
clickhouse_sink.py, unconditionally -- there is no code path where it
is anything else. The tools the LLM can invoke are read-only (see
tools.py's docstring); the recommendation write itself is a
deterministic, code-controlled action, not something the LLM triggers.

CASCADE_AGENT_MAX_INCIDENTS bounds the TOTAL row count this deployment
will ever let agent_recommendations reach (checked against the table
itself, not an in-memory counter, so it holds even if Kubernetes
restarts this pod) -- a demo/verification-run cap so a live run doesn't
fire a real LLM call for every one of a large incident backlog. Unset
(the default) means unlimited, the production shape.
"""

import os
import sys
import time

import clickhouse_connect
from langchain.agents import create_agent
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

from agent_resolution_layer.clickhouse_sink import RecommendationSink
from agent_resolution_layer.tools import query_recent_pipeline_metrics, search_runbooks

CLICKHOUSE_HOST = os.environ.get("CASCADE_CLICKHOUSE_HOST", "localhost")
POLL_INTERVAL_SECONDS = 5
BATCH_LIMIT = 5
GEMINI_MODEL = os.environ.get("CASCADE_GEMINI_MODEL", "gemini-2.5-flash")

MAX_INCIDENTS_ENV = os.environ.get("CASCADE_AGENT_MAX_INCIDENTS")
MAX_INCIDENTS = int(MAX_INCIDENTS_ENV) if MAX_INCIDENTS_ENV else None


class Recommendation(BaseModel):
    root_cause_summary: str = Field(description="1-3 sentence root cause summary grounded in the tool outputs")
    recommended_action: str = Field(description="A concrete, specific next step an operator should take")
    confidence: float = Field(description="Confidence in this assessment, 0.0 to 1.0", ge=0.0, le=1.0)


SYSTEM_PROMPT = """You are an incident investigation assistant for the Cascade Data Sentinel \
pipeline. You are given one incident: a faulty_node and its blast radius from a lineage graph. \
Investigate using the tools available -- query recent pipeline metrics for hard numbers, and \
search runbooks for prior operational guidance -- before concluding anything. Ground your answer \
in what the tools actually returned; do not speculate beyond it. You have no ability to execute \
any action -- your output is a read-only recommendation for a human to review."""


def _fetch_unprocessed_incidents(client):
    # ClickHouse doesn't support correlated NOT EXISTS subqueries
    # (UNSUPPORTED_METHOD resolving the outer column) -- LEFT ANTI JOIN
    # is the native, idiomatic way to express "rows with no match".
    query = f"""
        SELECT li.incident_id, li.pipeline_id, li.faulty_node, li.blast_radius_nodes
        FROM default.lineage_incident_log li
        LEFT ANTI JOIN default.agent_recommendations ar ON li.incident_id = ar.incident_id
        ORDER BY li.detected_at ASC
        LIMIT {BATCH_LIMIT}
    """
    return client.query(query).result_rows


def _total_recommendations(client) -> int:
    return client.query("SELECT count(*) FROM default.agent_recommendations").result_rows[0][0]


def _require_api_key():
    if not os.environ.get("GOOGLE_API_KEY") and not os.environ.get("GEMINI_API_KEY"):
        print(
            "FATAL: GOOGLE_API_KEY (or GEMINI_API_KEY) is not set in this container's "
            "environment. Set it on the agent-resolution-layer Deployment (as a Secret-backed "
            "env var, not a plain manifest value) before this service can run. Exiting.",
            file=sys.stderr,
        )
        sys.exit(1)


def _build_agent():
    llm = ChatGoogleGenerativeAI(model=GEMINI_MODEL, temperature=0)
    tools = [query_recent_pipeline_metrics, search_runbooks]
    # LangChain 1.x's unified agent factory: one tool-calling loop, final
    # answer coerced into the Recommendation schema via response_format
    # (LangGraph under the hood) -- no separate summarization call needed.
    return create_agent(model=llm, tools=tools, system_prompt=SYSTEM_PROMPT, response_format=Recommendation)


def _investigate(agent, incident_id: str, pipeline_id: str,
                  faulty_node: str, blast_radius_nodes: list) -> Recommendation:
    investigation_input = (
        f"Incident {incident_id}: faulty_node='{faulty_node}', pipeline_id='{pipeline_id}', "
        f"blast_radius={blast_radius_nodes}. Investigate using your tools, scoped to "
        f"pipeline_id='{pipeline_id}'."
    )
    result = agent.invoke({"messages": [("user", investigation_input)]})
    return result["structured_response"]


def main():
    _require_api_key()

    client = clickhouse_connect.get_client(host=CLICKHOUSE_HOST, port=8123)
    agent = _build_agent()
    sink = RecommendationSink()

    print(f"Agent Resolution Layer polling lineage_incident_log every {POLL_INTERVAL_SECONDS}s. "
          f"max_incidents={MAX_INCIDENTS if MAX_INCIDENTS is not None else 'unlimited'}.")

    while True:
        total = _total_recommendations(client)
        if MAX_INCIDENTS is not None and total >= MAX_INCIDENTS:
            print(f"[CAP REACHED] agent_recommendations has {total} row(s) (cap={MAX_INCIDENTS}). Idling.")
            time.sleep(POLL_INTERVAL_SECONDS)
            continue

        rows = _fetch_unprocessed_incidents(client)
        if not rows:
            time.sleep(POLL_INTERVAL_SECONDS)
            continue

        for incident_id, pipeline_id, faulty_node, blast_radius_nodes in rows:
            total = _total_recommendations(client)
            if MAX_INCIDENTS is not None and total >= MAX_INCIDENTS:
                break

            print(f"[INVESTIGATING] incident_id={incident_id} pipeline_id={pipeline_id} faulty_node={faulty_node}")
            try:
                recommendation = _investigate(
                    agent, incident_id, pipeline_id, faulty_node, blast_radius_nodes
                )
                sink.record(
                    incident_id, pipeline_id, recommendation.root_cause_summary,
                    recommendation.recommended_action, recommendation.confidence,
                )
                print(f"[RECOMMENDATION] incident_id={incident_id} "
                      f"confidence={recommendation.confidence:.2f} requires_approval=1")
            except Exception as e:
                print(f"[ERROR] failed to process incident_id={incident_id}: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
