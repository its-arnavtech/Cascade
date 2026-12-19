"""
Core Observability Worker
(POC doc, Section 2 -- Cascade Data Sentinel)

Consumes 'retail.transactions.v1' from Redpanda, validates each packet,
ships metrics to ClickHouse in 500ms micro-batches, and -- on the first
failure it sees in a run -- traces the fault back to its producer node
using the NetworkX lineage graph, timing that trace explicitly so it's
easy to eyeball against the <5ms lineage requirement without needing
the verification script.
"""

import os
import time

from kafka import KafkaConsumer

from worker.validator import validate_contract_packet
from worker.lineage import build_poc_lineage, trace_upstream_source
from worker.clickhouse_sink import ClickHouseMetricSink

TOPIC = "retail.transactions.v1"
# Phase 1 in-cluster runs override the hostname (e.g. redpanda:9092);
# the default preserves the Phase 0 local behavior.
BROKER = os.environ.get("CASCADE_BROKER", "localhost:9092")


def main():
    consumer = KafkaConsumer(
        TOPIC,
        bootstrap_servers=BROKER,
        auto_offset_reset="earliest",
        enable_auto_commit=True,
        group_id="cascade-sentinel-worker",
    )
    sink = ClickHouseMetricSink()
    lineage_graph = build_poc_lineage()

    processed = 0
    invalid = 0
    traced_once = False

    print(f"Worker consuming '{TOPIC}' @ {BROKER}. Ctrl+C to stop.")
    try:
        for message in consumer:
            result = validate_contract_packet(message.value)
            sink.record(result)
            processed += 1

            if result["is_valid"] == 0:
                invalid += 1
                if not traced_once:
                    trace_start = time.perf_counter()
                    path = trace_upstream_source(lineage_graph, "cascade_sentinel_worker")
                    trace_ms = (time.perf_counter() - trace_start) * 1000.0
                    print(f"[ANOMALY] error_type={result['error_type']} "
                          f"| lineage trace: {path} | trace_latency_ms={trace_ms:.4f}")
                    traced_once = True

            if processed % 100 == 0:
                print(f"[processed={processed}] invalid={invalid}")
    except KeyboardInterrupt:
        print(f"\nStopped. processed={processed} invalid={invalid}")
    finally:
        sink.close()
        consumer.close()


if __name__ == "__main__":
    main()
