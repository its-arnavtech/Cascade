"""
ClickHouse Storage Sink -- Agent Resolution Layer

Writes the agent's final recommendation row using the default (not
read-only) ClickHouse credential. This is a single, deterministic,
code-controlled INSERT of the agent's own output -- not something the
LLM or the tool-calling loop can reach; the tools the LLM can actually
invoke (tools.py) connect as the read-only `agent_readonly` user
instead.

requires_approval is hardcoded to 1 here, always -- there is no
parameter, no branch, no code path in this file that could write
anything else. No execution path exists yet, matching the PDD's
deny-by-default principle.
"""

import os
from datetime import datetime, timezone

import clickhouse_connect

REQUIRES_APPROVAL = 1


class RecommendationSink:
    def __init__(self, host=None, port=8123):
        host = host or os.environ.get("CASCADE_CLICKHOUSE_HOST", "localhost")
        self.client = clickhouse_connect.get_client(host=host, port=port)

    def record(self, incident_id: str, pipeline_id: str, root_cause_summary: str,
               recommended_action: str, confidence: float):
        self.client.insert(
            "default.agent_recommendations",
            [[
                incident_id,
                pipeline_id,
                root_cause_summary,
                recommended_action,
                confidence,
                REQUIRES_APPROVAL,
                datetime.now(timezone.utc),
            ]],
            column_names=[
                "incident_id", "pipeline_id", "root_cause_summary",
                "recommended_action", "confidence", "requires_approval", "created_at",
            ],
        )

    def close(self):
        pass
