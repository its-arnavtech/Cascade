"""
LangChain Tools -- Agent Resolution Layer
(PDD Section 2 -- Cascade Data Sentinel, Phase 2 Slice 3)

Two tools, both read-only:

  - query_recent_pipeline_metrics: deterministic ClickHouse query,
    connecting as the dedicated `agent_readonly` user (native readonly=1
    profile -- INSERT/ALTER/DROP etc. are rejected server-side by
    ClickHouse itself, not just by convention here).
  - search_runbooks: semantic search against the seeded Qdrant runbook
    collection. Qdrant's OSS RBAC doesn't offer as granular a read-only
    guarantee as ClickHouse's readonly profile, so this is read-only BY
    CONSTRUCTION instead: the only Qdrant client call anywhere in this
    module is .search() -- no upsert/delete call exists in this file.
    (seed_qdrant.py, which DOES write, is a separate, explicitly-run
    setup step, not part of the agent's runtime code path.)
"""

import os

import clickhouse_connect
from langchain_core.tools import tool
from qdrant_client import QdrantClient
from sentence_transformers import SentenceTransformer

CLICKHOUSE_HOST = os.environ.get("CASCADE_CLICKHOUSE_HOST", "localhost")
CLICKHOUSE_READONLY_USER = os.environ.get("CASCADE_CLICKHOUSE_READONLY_USER", "agent_readonly")
QDRANT_HOST = os.environ.get("CASCADE_QDRANT_HOST", "localhost")
QDRANT_COLLECTION = "cascade_runbooks"
EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"

_embedding_model = None


def _get_embedding_model() -> SentenceTransformer:
    global _embedding_model
    if _embedding_model is None:
        _embedding_model = SentenceTransformer(EMBEDDING_MODEL_NAME)
    return _embedding_model


def _readonly_clickhouse_client():
    return clickhouse_connect.get_client(
        host=CLICKHOUSE_HOST, port=8123, username=CLICKHOUSE_READONLY_USER, password=""
    )


@tool
def query_recent_pipeline_metrics(pipeline_id: str) -> str:
    """Deterministic, read-only ClickHouse query: summarizes the last 6 hours of
    validation errors and drift evaluations for the given pipeline_id. Use this
    to ground root-cause analysis in actual recent telemetry, not just the
    single triggering incident."""
    client = _readonly_clickhouse_client()

    validation = client.query(
        "SELECT error_type, count(*) AS n, avg(latency_ms) AS avg_latency_ms "
        "FROM default.poc_data_quality_metrics "
        "WHERE pipeline_id = {pipeline_id:String} AND metric_timestamp > now() - INTERVAL 6 HOUR "
        "GROUP BY error_type ORDER BY n DESC",
        parameters={"pipeline_id": pipeline_id},
    ).result_rows

    drift = client.query(
        "SELECT field_name, count(*) AS evaluations, sum(drift_detected) AS drift_flagged, "
        "max(psi_value) AS max_psi, min(ks_p_value) AS min_ks_p "
        "FROM default.drift_engine_metrics "
        "WHERE pipeline_id = {pipeline_id:String} AND window_ts > now() - INTERVAL 6 HOUR "
        "GROUP BY field_name",
        parameters={"pipeline_id": pipeline_id},
    ).result_rows

    lines = [f"Validation errors for pipeline '{pipeline_id}' in the last 6 hours:"]
    if validation:
        for error_type, n, avg_latency_ms in validation:
            lines.append(f"  - {error_type}: {n} record(s), avg latency {avg_latency_ms:.4f}ms")
    else:
        lines.append("  (none)")

    lines.append(f"Drift evaluations for pipeline '{pipeline_id}' in the last 6 hours:")
    if drift:
        for field_name, evaluations, drift_flagged, max_psi, min_ks_p in drift:
            lines.append(f"  - {field_name}: {evaluations} evaluation(s), {drift_flagged} flagged drift, "
                         f"max PSI {max_psi:.4f}, min KS p-value {min_ks_p:.6g}")
    else:
        lines.append("  (none)")

    return "\n".join(lines)


@tool
def search_runbooks(query: str, top_k: int = 2) -> str:
    """Semantic search over seeded operational runbooks in Qdrant. Use this to
    find prior guidance relevant to the incident's symptoms, e.g. 'customer_id
    type mismatch' or 'revenue distribution drift'."""
    model = _get_embedding_model()
    vector = model.encode(query).tolist()

    client = QdrantClient(host=QDRANT_HOST, port=6333)
    hits = client.query_points(collection_name=QDRANT_COLLECTION, query=vector, limit=top_k).points

    if not hits:
        return "No matching runbooks found."

    lines = []
    for hit in hits:
        payload = hit.payload or {}
        lines.append(f"[{payload.get('title', 'untitled')}] (score={hit.score:.3f})\n{payload.get('text', '')}")
    return "\n\n".join(lines)
