"""
Contract Validation Daemon
(PDD Section 5 / POC doc Section 2 -- Cascade Data Sentinel, Phase 2 Slice 1)

Standalone promotion of the Phase 0/1 worker's validation half into its
own deployable microservice, per PDD Section 2's split: this daemon and
the Statistical Drift Engine are two INDEPENDENT consumer groups on the
same raw topic, not a pipeline stage feeding into the other.

Consumes 'retail.transactions.v1' under its own consumer group, validates
each packet against the retail transaction contract, ships metrics to
ClickHouse in 500ms micro-batches, and -- on the first failure it sees in
a run -- traces the fault back to its producer node using the NetworkX
lineage graph. Logic is unchanged from worker/: validator.py,
clickhouse_sink.py, and lineage.py are copied verbatim so the Phase 0/1
behavior and criteria (validation latency, anomalous capture rate,
lineage resolution) hold identically here.

Phase 2 Slice 2 addition: every violation also publishes a small event to
'cascade.anomalies.v1' (see anomaly_publisher.py) for the Lineage Graph
Processor to pick up independently. This is additive -- the
poc_data_quality_metrics write above is unchanged.
"""

import os
import time

from kafka import KafkaConsumer

from contract_validation_daemon.validator import validate_contract_packet
from contract_validation_daemon.lineage import build_poc_lineage, trace_upstream_source
from contract_validation_daemon.clickhouse_sink import ClickHouseMetricSink
from contract_validation_daemon.anomaly_publisher import AnomalyPublisher

TOPIC = "retail.transactions.v1"
BROKER = os.environ.get("CASCADE_BROKER", "localhost:9092")
GROUP_ID = "contract-validation-daemon"


def main():
    consumer = KafkaConsumer(
        TOPIC,
        bootstrap_servers=BROKER,
        auto_offset_reset="earliest",
        enable_auto_commit=True,
        group_id=GROUP_ID,
    )
    sink = ClickHouseMetricSink()
    anomaly_publisher = AnomalyPublisher()
    lineage_graph = build_poc_lineage()

    processed = 0
    invalid = 0
    traced_once = False

    print(f"Contract Validation Daemon consuming '{TOPIC}' @ {BROKER} (group={GROUP_ID}). Ctrl+C to stop.")
    try:
        for message in consumer:
            result = validate_contract_packet(message.value)
            sink.record(result)
            processed += 1

            if result["is_valid"] == 0:
                invalid += 1
                anomaly_publisher.publish(error_type=result["error_type"])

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
        anomaly_publisher.close()
        consumer.close()


if __name__ == "__main__":
    main()
