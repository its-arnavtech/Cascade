"""
Phase 2, Slice 1 Verification
(PDD Section 2 / Section 8 -- Cascade Data Sentinel)

Run this AFTER the kind cluster (infra/terraform/local) is up, the full
Phase 2 Slice 1 stack is deployed (redpanda, clickhouse, qdrant,
contract-validation-daemon, statistical-drift-engine), and the extended
generator has streamed past both chaos windows: the Phase 0/1 structural
corruption window (seq 500-549) and the new Gradient Scalar Drift
Profile (seq 550-849, revenue's mean ramping ~35%) -- see
generator/synthetic_generator.py.

Checks:
  1-3. The three original Phase 0/1 criteria, unmodified: Inline
       Validation Latency, Anomalous Capture Rate, Lineage Path
       Resolution -- now produced by contract-validation-daemon instead
       of the old worker/, but reading the same poc_data_quality_metrics
       table with the same unchanged validation logic.
  4. PSI Drift Detection   -- among the first two drift_engine_metrics
     evaluation cycles for field 'revenue' (ordered by window_ts), at
     least one has psi_value > PSI_THRESHOLD.
  5. KS Drift Detection    -- among that same first-two-cycles window,
     at least one has drift_detected = 1 with ks_p_value < KS_THRESHOLD.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import clickhouse_connect

from verification.verify_poc import (
    check_validation_latency,
    check_anomalous_capture_rate,
    check_lineage_resolution,
)

FIELD_NAME = "revenue"
EVAL_CYCLES_TO_CHECK = 2
PSI_THRESHOLD = 0.2
KS_P_THRESHOLD = 0.01


def _first_n_drift_evals(client, n: int):
    result = client.query(
        "SELECT window_ts, psi_value, ks_statistic, ks_p_value, drift_detected "
        "FROM default.drift_engine_metrics "
        f"WHERE field_name = '{FIELD_NAME}' "
        "ORDER BY window_ts ASC "
        f"LIMIT {n}"
    )
    return result.result_rows


def check_psi_drift_detection(client) -> tuple:
    rows = _first_n_drift_evals(client, EVAL_CYCLES_TO_CHECK)
    if not rows:
        return False, f"no drift_engine_metrics rows found for field '{FIELD_NAME}'"
    psi_values = [row[1] for row in rows]
    passed = any(psi > PSI_THRESHOLD for psi in psi_values)
    formatted = ", ".join(f"{psi:.4f}" for psi in psi_values)
    return passed, (f"first {len(rows)} eval cycle(s) psi = [{formatted}] "
                     f"(threshold > {PSI_THRESHOLD})")


def check_ks_drift_detection(client) -> tuple:
    rows = _first_n_drift_evals(client, EVAL_CYCLES_TO_CHECK)
    if not rows:
        return False, f"no drift_engine_metrics rows found for field '{FIELD_NAME}'"
    passed = any(row[4] == 1 and row[3] < KS_P_THRESHOLD for row in rows)
    formatted = ", ".join(f"(p={row[3]:.6g}, drift_detected={bool(row[4])})" for row in rows)
    return passed, (f"first {len(rows)} eval cycle(s): [{formatted}] "
                     f"(threshold: drift_detected=true, p < {KS_P_THRESHOLD})")


def main():
    client = clickhouse_connect.get_client(host="localhost", port=8123)

    checks = [
        ("Inline Validation Latency", check_validation_latency(client)),
        ("Anomalous Capture Rate", check_anomalous_capture_rate(client)),
        ("Lineage Path Resolution", check_lineage_resolution()),
        ("PSI Drift Detection", check_psi_drift_detection(client)),
        ("KS Drift Detection", check_ks_drift_detection(client)),
    ]

    print(f"\n{'CRITERION':<28}{'RESULT':<8}DETAIL")
    print("-" * 100)
    all_passed = True
    for name, (passed, detail) in checks:
        status = "PASS" if passed else "FAIL"
        all_passed = all_passed and passed
        print(f"{name:<28}{status:<8}{detail}")
    print("-" * 100)
    print("PHASE 2 SLICE 1: ALL CRITERIA PASSED" if all_passed else "PHASE 2 SLICE 1: ONE OR MORE CRITERIA FAILED")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
