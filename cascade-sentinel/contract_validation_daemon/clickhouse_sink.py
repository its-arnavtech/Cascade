"""
ClickHouse Storage Sink
(POC doc, Section 6 -- Cascade Data Sentinel; Phase 2 Slice 5 dual-write)

Batches validation metric records in memory and flushes them into
poc_data_quality_metrics every 500ms, per the POC's "micro-batches every
500ms" storage requirement. Phase 2 Slice 5 adds an ADDITIONAL,
simultaneous flush into production_data_telemetry (PDD Section 6's
ReplacingMergeTree production schema) -- poc_data_quality_metrics is
unchanged and still what Phase 0/1's tests and verify_poc.py read.
"""

import os
import time
import threading
from datetime import datetime, timezone

import clickhouse_connect

from contract_validation_daemon.validator import CONTRACT

FLUSH_INTERVAL_SECONDS = 0.5
PIPELINE_ID = "retail_billing_stream"
SCHEMA_VERSION = CONTRACT["version"]


class ClickHouseMetricSink:
    def __init__(self, host=None, port=8123):
        # Phase 1 in-cluster runs override the hostname (e.g. clickhouse);
        # the default preserves the Phase 0 local behavior.
        host = host or os.environ.get("CASCADE_CLICKHOUSE_HOST", "localhost")
        self.client = clickhouse_connect.get_client(host=host, port=port)
        self._buffer = []
        self._production_buffer = []
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._flush_thread = threading.Thread(target=self._flush_loop, daemon=True)
        self._flush_thread.start()

    def record(self, metric_record: dict, processed_records: int = 1):
        timestamp = datetime.fromtimestamp(metric_record["metric_timestamp"], tz=timezone.utc)
        with self._lock:
            self._buffer.append([
                PIPELINE_ID,
                timestamp,
                metric_record["is_valid"],
                metric_record["error_type"],
                metric_record["latency_ms"],
                processed_records,
            ])
            self._production_buffer.append([
                PIPELINE_ID,
                metric_record.get("event_id", ""),
                timestamp,
                metric_record["is_valid"],
                metric_record["error_type"],
                metric_record["latency_ms"],
                SCHEMA_VERSION,
            ])

    def _flush_loop(self):
        while not self._stop_event.is_set():
            time.sleep(FLUSH_INTERVAL_SECONDS)
            self.flush()

    def flush(self):
        with self._lock:
            if not self._buffer:
                return
            rows, self._buffer = self._buffer, []
            production_rows, self._production_buffer = self._production_buffer, []
        self.client.insert(
            "default.poc_data_quality_metrics",
            rows,
            column_names=[
                "pipeline_id", "metric_timestamp", "is_valid",
                "error_type", "latency_ms", "processed_records",
            ],
        )
        self.client.insert(
            "default.production_data_telemetry",
            production_rows,
            column_names=[
                "pipeline_id", "event_id", "metric_timestamp",
                "is_valid", "error_type", "latency_ms", "schema_version",
            ],
        )

    def close(self):
        self._stop_event.set()
        self._flush_thread.join(timeout=2)
        self.flush()  # final drain
