"""
ClickHouse Storage Sink
(POC doc, Section 6 -- Cascade Data Sentinel)

Batches validation metric records in memory and flushes them into
poc_data_quality_metrics every 500ms, per the POC's "micro-batches every
500ms" storage requirement.
"""

import os
import time
import threading
from datetime import datetime, timezone

import clickhouse_connect

FLUSH_INTERVAL_SECONDS = 0.5
PIPELINE_ID = "retail_billing_stream"


class ClickHouseMetricSink:
    def __init__(self, host=None, port=8123):
        # Phase 1 in-cluster runs override the hostname (e.g. clickhouse);
        # the default preserves the Phase 0 local behavior.
        host = host or os.environ.get("CASCADE_CLICKHOUSE_HOST", "localhost")
        self.client = clickhouse_connect.get_client(host=host, port=port)
        self._buffer = []
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._flush_thread = threading.Thread(target=self._flush_loop, daemon=True)
        self._flush_thread.start()

    def record(self, metric_record: dict, processed_records: int = 1):
        with self._lock:
            self._buffer.append([
                PIPELINE_ID,
                datetime.fromtimestamp(metric_record["metric_timestamp"], tz=timezone.utc),
                metric_record["is_valid"],
                metric_record["error_type"],
                metric_record["latency_ms"],
                processed_records,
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
        self.client.insert(
            "default.poc_data_quality_metrics",
            rows,
            column_names=[
                "pipeline_id", "metric_timestamp", "is_valid",
                "error_type", "latency_ms", "processed_records",
            ],
        )

    def close(self):
        self._stop_event.set()
        self._flush_thread.join(timeout=2)
        self.flush()  # final drain
