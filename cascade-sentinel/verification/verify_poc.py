"""
POC Verification Strategy
(POC doc, Section 8 -- Cascade Data Sentinel, Phase 0 criteria)

Run this AFTER the generator has streamed past seq 550 and the worker
has consumed the backlog. Checks:

  1. Inline Validation Latency   -- avg(latency_ms) < 15.0
  2. Anomalous Capture Rate      -- exactly 50 records with
                                    is_valid=0 AND error_type='TypeMismatch_customer_id'
  3. Lineage Path Resolution     -- reverse traversal reaches
                                    'checkout_service' in < 5ms

Phase 1's two additional criteria (Terraform Apply Parity, Cost
Guardrail) are evaluated separately once this passes locally -- see the
POC doc Section 8 table for those.
"""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import clickhouse_connect

from worker.lineage import build_poc_lineage, trace_upstream_source

LATENCY_THRESHOLD_MS = 15.0
EXPECTED_CORRUPTED_COUNT = 50
LINEAGE_THRESHOLD_MS = 5.0


def check_validation_latency(client) -> tuple[bool, str]:
    result = client.query(
        "SELECT avg(latency_ms) FROM default.poc_data_quality_metrics"
    )
    avg_latency = result.result_rows[0][0]
    passed = avg_latency is not None and avg_latency < LATENCY_THRESHOLD_MS
    return passed, f"avg latency = {avg_latency:.4f} ms (threshold < {LATENCY_THRESHOLD_MS} ms)"


def check_anomalous_capture_rate(client) -> tuple[bool, str]:
    result = client.query(
        "SELECT count(*) FROM default.poc_data_quality_metrics "
        "WHERE is_valid = 0 AND error_type = 'TypeMismatch_customer_id'"
    )
    count = result.result_rows[0][0]
    passed = count == EXPECTED_CORRUPTED_COUNT
    return passed, f"matching records = {count} (expected exactly {EXPECTED_CORRUPTED_COUNT})"


def check_lineage_resolution() -> tuple[bool, str]:
    G = build_poc_lineage()
    start = time.perf_counter()
    path = trace_upstream_source(G, "cascade_sentinel_worker")
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    nodes_in_path = {node for edge in path for node in edge}
    reached_producer = "checkout_service" in nodes_in_path
    passed = reached_producer and elapsed_ms < LINEAGE_THRESHOLD_MS
    return passed, (f"reached checkout_service={reached_producer}, "
                     f"trace latency = {elapsed_ms:.4f} ms (threshold < {LINEAGE_THRESHOLD_MS} ms)")


def main():
    client = clickhouse_connect.get_client(host="localhost", port=8123)

    checks = [
        ("Inline Validation Latency", check_validation_latency(client)),
        ("Anomalous Capture Rate", check_anomalous_capture_rate(client)),
        ("Lineage Path Resolution", check_lineage_resolution()),
    ]

    print(f"\n{'CRITERION':<32}{'RESULT':<8}DETAIL")
    print("-" * 90)
    all_passed = True
    for name, (passed, detail) in checks:
        status = "PASS" if passed else "FAIL"
        all_passed = all_passed and passed
        print(f"{name:<32}{status:<8}{detail}")
    print("-" * 90)
    print("PHASE 0: ALL CRITERIA PASSED" if all_passed else "PHASE 0: ONE OR MORE CRITERIA FAILED")


if __name__ == "__main__":
    main()
