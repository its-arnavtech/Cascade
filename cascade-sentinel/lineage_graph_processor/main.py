"""
Lineage Graph Processor
(PDD Section 9 -- Cascade Data Sentinel, Phase 2 Slice 2)

Own consumer group on 'cascade.anomalies.v1' -- independent of the
Contract Validation Daemon and Statistical Drift Engine that publish to
it. For each incoming anomaly event, computes the forward blast radius
from the reported faulty_node using the SAME fixed 5-node lineage graph
(build_poc_lineage, calculate_blast_radius) copied unchanged from
worker/lineage.py, and writes one row to lineage_incident_log.

Note: lineage_incident_log carries pipeline_id in addition to the
originally specified columns (incident_id, faulty_node,
blast_radius_nodes, trace_latency_ms, detected_at) -- Slice 3's
ClickHouse tool needs it to scope its query to the right pipeline, and
the anomaly event already carries it, so plumbing it through here avoids
a fragile hardcoded assumption downstream.
"""

import json
import os
import time
from datetime import datetime

from kafka import KafkaConsumer

from lineage_graph_processor.lineage import build_poc_lineage, calculate_blast_radius
from lineage_graph_processor.clickhouse_sink import LineageIncidentSink

TOPIC = "cascade.anomalies.v1"
BROKER = os.environ.get("CASCADE_BROKER", "localhost:9092")
GROUP_ID = "lineage-graph-processor"


def main():
    consumer = KafkaConsumer(
        TOPIC,
        bootstrap_servers=BROKER,
        auto_offset_reset="earliest",
        enable_auto_commit=True,
        group_id=GROUP_ID,
    )
    sink = LineageIncidentSink()
    lineage_graph = build_poc_lineage()

    processed = 0
    print(f"Lineage Graph Processor consuming '{TOPIC}' @ {BROKER} (group={GROUP_ID}). Ctrl+C to stop.")
    try:
        for message in consumer:
            try:
                event = json.loads(message.value.decode("utf-8"))
            except Exception:
                continue

            incident_id = event.get("incident_id")
            pipeline_id = event.get("pipeline_id", "")
            faulty_node = event.get("faulty_node", "")
            detected_at_raw = event.get("detected_at")
            try:
                detected_at = datetime.fromisoformat(detected_at_raw)
            except (TypeError, ValueError):
                detected_at = datetime.now()

            trace_start = time.perf_counter()
            blast_radius_nodes = calculate_blast_radius(lineage_graph, faulty_node)
            trace_ms = (time.perf_counter() - trace_start) * 1000.0

            sink.record(incident_id, pipeline_id, faulty_node, blast_radius_nodes, trace_ms, detected_at)
            processed += 1

            print(f"[INCIDENT] incident_id={incident_id} faulty_node={faulty_node} "
                  f"blast_radius={blast_radius_nodes} trace_latency_ms={trace_ms:.4f}")

            if processed % 25 == 0:
                print(f"[processed={processed}]")
    except KeyboardInterrupt:
        print(f"\nStopped. processed={processed}")
    finally:
        sink.close()
        consumer.close()


if __name__ == "__main__":
    main()
