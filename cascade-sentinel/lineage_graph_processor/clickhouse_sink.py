"""
ClickHouse Storage Sink -- Lineage Graph Processor

One row per anomaly event processed. Anomaly volume tracks the Contract
Validation Daemon's invalid-record rate (comparable to
poc_data_quality_metrics), so this writes synchronously per incident,
same rationale as the Statistical Drift Engine's sink -- no buffering
thread needed at this volume.
"""

import os
from datetime import datetime, timezone

import clickhouse_connect

PIPELINE_ID = "retail_billing_stream"


class LineageIncidentSink:
    def __init__(self, host=None, port=8123):
        host = host or os.environ.get("CASCADE_CLICKHOUSE_HOST", "localhost")
        self.client = clickhouse_connect.get_client(host=host, port=port)

    def record(self, incident_id: str, pipeline_id: str, faulty_node: str,
               blast_radius_nodes: list, trace_latency_ms: float, detected_at: datetime):
        self.client.insert(
            "default.lineage_incident_log",
            [[
                incident_id,
                pipeline_id,
                faulty_node,
                blast_radius_nodes,
                trace_latency_ms,
                detected_at,
            ]],
            column_names=[
                "incident_id", "pipeline_id", "faulty_node",
                "blast_radius_nodes", "trace_latency_ms", "detected_at",
            ],
        )

    def close(self):
        pass
