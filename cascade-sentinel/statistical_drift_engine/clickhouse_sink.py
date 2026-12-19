"""
ClickHouse Storage Sink -- Statistical Drift Engine

Each PSI/KS evaluation cycle produces a single row, and cycles are
infrequent (every EVAL_STRIDE messages, not every message) -- so unlike
the Contract Validation Daemon's micro-batched sink, this writes
synchronously per evaluation. No buffering thread needed at this volume.
"""

import os
from datetime import datetime, timezone

import clickhouse_connect

PIPELINE_ID = "retail_billing_stream"


class DriftMetricSink:
    def __init__(self, host=None, port=8123):
        # Phase 1 in-cluster runs override the hostname (e.g. clickhouse);
        # the default preserves local-run behavior.
        host = host or os.environ.get("CASCADE_CLICKHOUSE_HOST", "localhost")
        self.client = clickhouse_connect.get_client(host=host, port=port)

    def record(self, field_name: str, psi_value: float, ks_statistic: float,
               ks_p_value: float, drift_detected: bool):
        self.client.insert(
            "default.drift_engine_metrics",
            [[
                PIPELINE_ID,
                datetime.now(timezone.utc),
                field_name,
                psi_value,
                ks_statistic,
                ks_p_value,
                1 if drift_detected else 0,
            ]],
            column_names=[
                "pipeline_id", "window_ts", "field_name",
                "psi_value", "ks_statistic", "ks_p_value", "drift_detected",
            ],
        )

    def close(self):
        pass
