"""
Phase 2, Slice 2 Verification
(PDD Section 2 -- Cascade Data Sentinel)

Run this AFTER the kind cluster is up, the full Phase 2 Slice 2 stack is
deployed (redpanda, clickhouse, qdrant, contract-validation-daemon,
statistical-drift-engine, lineage-graph-processor, inbound-gateway), and
the synthetic-generator Job has run to completion THROUGH the Inbound
Gateway (CASCADE_GATEWAY_URL set) rather than producing directly to
Kafka.

Checks:
  1. Anomaly Event Published -- cascade.anomalies.v1 carries at least one
     event per corrupted record in the existing structural-corruption
     window (exactly 50 TypeMismatch_customer_id events expected, same
     count as the Phase 0/1 Anomalous Capture Rate criterion).
  2. Lineage Incident Log Blast Radius -- lineage_incident_log has at
     least one row whose blast_radius_nodes includes
     executive_revenue_dashboard.
  3. Go Gateway No Data Loss + Overhead -- count of messages the
     generator Job attempted to send (its CASCADE_GENERATOR_MAX_SEQ)
     equals the count actually landed on retail.transactions.v1
     (pass/fail gate). Overhead is measured directly (N benchmark POSTs
     to /ingest) and reported as an actual number, not gated against an
     arbitrary threshold.

Requires: kubectl pointed at the cluster, and port-forwards for
clickhouse (8123), redpanda's EXTERNAL listener (9092 -> pod 9093, see
infra/k8s/redpanda.yaml), and inbound-gateway (8080) all active on the
host.
"""

import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import clickhouse_connect
import requests
from kafka import KafkaConsumer

ANOMALY_TOPIC = "cascade.anomalies.v1"
TRANSACTIONS_TOPIC = "retail.transactions.v1"
BROKER = "localhost:9092"
GATEWAY_URL = os.environ.get("CASCADE_GATEWAY_URL_HOST", "http://localhost:8080/ingest")

EXPECTED_ANOMALY_COUNT = 50  # matches the structural-corruption window (Phase 0/1)
# Generous: a brand-new consumer group's first join/sync/partition-assignment
# round trip has been observed to take several seconds in this environment
# (kind's nested Docker Desktop/WSL2 networking), on top of actual fetch time.
CONSUMER_IDLE_TIMEOUT_MS = 25000
BENCHMARK_SAMPLES = 20

_SHELL = os.name == "nt"


def _count_topic_messages(topic: str, match=None) -> int:
    consumer = KafkaConsumer(
        topic,
        bootstrap_servers=BROKER,
        auto_offset_reset="earliest",
        enable_auto_commit=False,
        group_id=f"verify-phase2-slice2-{uuid.uuid4()}",
        consumer_timeout_ms=CONSUMER_IDLE_TIMEOUT_MS,
    )
    count = 0
    for message in consumer:
        if match is None:
            count += 1
            continue
        try:
            data = json.loads(message.value.decode("utf-8"))
        except Exception:
            continue
        if match(data):
            count += 1
    consumer.close()
    return count


def check_anomaly_event_published() -> tuple:
    count = _count_topic_messages(
        ANOMALY_TOPIC, match=lambda d: d.get("error_type") == "TypeMismatch_customer_id"
    )
    passed = count == EXPECTED_ANOMALY_COUNT
    return passed, (f"{ANOMALY_TOPIC} carries {count} TypeMismatch_customer_id "
                     f"events (expected exactly {EXPECTED_ANOMALY_COUNT})")


def check_lineage_incident_log(client) -> tuple:
    result = client.query(
        "SELECT count(*) FROM default.lineage_incident_log "
        "WHERE has(blast_radius_nodes, 'executive_revenue_dashboard')"
    )
    count = result.result_rows[0][0]
    passed = count > 0
    return passed, f"{count} lineage_incident_log row(s) with executive_revenue_dashboard in blast radius"


def _job_env_value(name: str) -> str:
    out = subprocess.run(
        ["kubectl", "get", "job/synthetic-generator", "-o",
         f"jsonpath={{.spec.template.spec.containers[0].env[?(@.name=='{name}')].value}}"],
        capture_output=True, text=True, check=True, shell=_SHELL,
    )
    return out.stdout.strip()


def _job_succeeded() -> bool:
    out = subprocess.run(
        ["kubectl", "get", "job/synthetic-generator", "-o", "jsonpath={.status.succeeded}"],
        capture_output=True, text=True, shell=_SHELL,
    )
    return out.stdout.strip() == "1"


def _benchmark_gateway_overhead(samples: int) -> tuple:
    latencies_ms = []
    for i in range(samples):
        event = {
            "event_id": str(uuid.uuid4()),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "producer_service": "verify-benchmark",
            "payload": {
                "transaction_id": f"BENCH-{i}", "customer_id": f"CUST-BENCH-{i}",
                "revenue": 10.0, "currency": "USD", "items_count": 1,
            },
        }
        start = time.perf_counter()
        resp = requests.post(GATEWAY_URL, json=event, timeout=5)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        resp.raise_for_status()
        latencies_ms.append(elapsed_ms)
    avg_ms = sum(latencies_ms) / len(latencies_ms)
    max_ms = max(latencies_ms)
    return avg_ms, max_ms


def check_gateway_no_data_loss_and_overhead() -> tuple:
    if not _job_succeeded():
        return False, "synthetic-generator Job has not completed successfully -- rerun it first"

    count_sent = int(_job_env_value("CASCADE_GENERATOR_MAX_SEQ"))
    # Count landed BEFORE sending benchmark probes, so the benchmark
    # traffic (sent after, for the overhead measurement) doesn't
    # contaminate the sent-vs-landed comparison.
    count_landed = _count_topic_messages(TRANSACTIONS_TOPIC)
    data_loss_passed = count_sent == count_landed

    avg_ms, max_ms = _benchmark_gateway_overhead(BENCHMARK_SAMPLES)

    detail = (f"sent={count_sent} landed={count_landed} (match={data_loss_passed}); "
              f"gateway overhead measured over {BENCHMARK_SAMPLES} requests: "
              f"avg={avg_ms:.2f}ms max={max_ms:.2f}ms (reported, not gated on a threshold)")
    return data_loss_passed, detail


def main():
    client = clickhouse_connect.get_client(host="localhost", port=8123)

    # Run the ClickHouse check immediately after acquiring the client
    # (get_client() itself already does one round trip for its version
    # check). In this environment, kubectl port-forward through kind's
    # nested Docker/WSL2 networking has been observed to drop the tunnel
    # if it sits idle for the ~10s the Kafka-based checks below take --
    # so ClickHouse work goes first, Kafka-idling checks go after.
    lineage_result = check_lineage_incident_log(client)
    anomaly_result = check_anomaly_event_published()
    gateway_result = check_gateway_no_data_loss_and_overhead()

    checks = [
        ("Anomaly Event Published", anomaly_result),
        ("Lineage Incident Log Blast Radius", lineage_result),
        ("Go Gateway No Data Loss + Overhead", gateway_result),
    ]

    print(f"\n{'CRITERION':<34}{'RESULT':<8}DETAIL")
    print("-" * 110)
    all_passed = True
    for name, (passed, detail) in checks:
        status = "PASS" if passed else "FAIL"
        all_passed = all_passed and passed
        print(f"{name:<34}{status:<8}{detail}")
    print("-" * 110)
    print("PHASE 2 SLICE 2: ALL CRITERIA PASSED" if all_passed else "PHASE 2 SLICE 2: ONE OR MORE CRITERIA FAILED")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
