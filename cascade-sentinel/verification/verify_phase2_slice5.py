"""
Phase 2, Slice 5 Verification -- Chaos Matrix
(PDD chaos matrix -- Cascade Data Sentinel)

Four scenarios. Each check queries ClickHouse for evidence the scenario
actually happened and actually behaved correctly -- not just that a
script ran without crashing.

  1. Column Drop Mutation -- confirms the generator's column-drop window
     (COLUMN_DROP_COUNT records with MissingField_currency) was detected,
     with average validation latency under 10ms.
  2. Gradient Scalar Drift -- already covered by Slice 1. This imports
     (does not reimplement) verify_phase2_slice1.py's own PSI/KS check
     functions and runs them against the current run's data -- a live
     re-verification against fresh data, not a stale citation of an old
     number.
  3. High-Volume Burst Latency -- requires chaos/burst_latency_test.js to
     have been run via k6 first (see that file's header for the exact
     command). Queries production_data_telemetry for records tagged
     event_id LIKE 'k6-burst-%' and confirms avg(latency_ms) < 45ms. No
     k6-tagged records means FAIL with a clear reason, never a silent
     skip counted as a pass.
  4. Node Failure -- requires the node-failure procedure (2-node kind
     cluster via infra/terraform/local's worker_node_count=1, a
     dedicated generator Job, `docker stop` on the worker node mid-run --
     see README) to have been run first. Confirms the cluster actually
     had 2 nodes, and that the dedicated job's configured send count
     matches records landed in poc_data_quality_metrics with
     metric_timestamp at or after the job's start time -- record-count
     continuity through the failure, not just "the job finished".
"""

import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import clickhouse_connect

from verification.verify_phase2_slice1 import check_psi_drift_detection, check_ks_drift_detection

COLUMN_DROP_FIELD = "currency"
COLUMN_DROP_EXPECTED_COUNT = 20
COLUMN_DROP_LATENCY_THRESHOLD_MS = 10.0

BURST_LATENCY_THRESHOLD_MS = 45.0

NODE_FAILURE_JOB_NAME = os.environ.get("CASCADE_NODE_FAILURE_JOB_NAME", "node-failure-test-generator")

_SHELL = os.name == "nt"


def check_column_drop_detection(client) -> tuple:
    result = client.query(
        "SELECT count(*), avg(latency_ms) FROM default.poc_data_quality_metrics "
        f"WHERE error_type = 'MissingField_{COLUMN_DROP_FIELD}'"
    )
    count, avg_latency_ms = result.result_rows[0]
    avg_latency_ms = avg_latency_ms or 0.0
    passed = count == COLUMN_DROP_EXPECTED_COUNT and avg_latency_ms < COLUMN_DROP_LATENCY_THRESHOLD_MS
    return passed, (f"{count} MissingField_{COLUMN_DROP_FIELD} record(s) (expected exactly "
                     f"{COLUMN_DROP_EXPECTED_COUNT}), avg latency {avg_latency_ms:.4f}ms "
                     f"(threshold < {COLUMN_DROP_LATENCY_THRESHOLD_MS}ms)")


def check_gradient_scalar_drift_recited(client) -> tuple:
    psi_passed, psi_detail = check_psi_drift_detection(client)
    ks_passed, ks_detail = check_ks_drift_detection(client)
    passed = psi_passed and ks_passed
    return passed, f"[re-run of Slice 1's own checks] PSI: {psi_detail} | KS: {ks_detail}"


def check_burst_latency_under_load(client) -> tuple:
    result = client.query(
        "SELECT count(*), avg(latency_ms), max(latency_ms) FROM default.production_data_telemetry "
        "WHERE event_id LIKE 'k6-burst-%'"
    )
    count, avg_latency_ms, max_latency_ms = result.result_rows[0]
    if not count:
        return False, ("no k6-burst-tagged records found in production_data_telemetry -- "
                        "run chaos/burst_latency_test.js first (see its header for the k6 command)")
    avg_latency_ms = avg_latency_ms or 0.0
    max_latency_ms = max_latency_ms or 0.0
    passed = avg_latency_ms < BURST_LATENCY_THRESHOLD_MS
    return passed, (f"{count} burst record(s), avg latency {avg_latency_ms:.4f}ms, "
                     f"max {max_latency_ms:.4f}ms (threshold: avg < {BURST_LATENCY_THRESHOLD_MS}ms)")


def check_node_failure_continuity(client) -> tuple:
    nodes_out = subprocess.run(
        ["kubectl", "get", "nodes", "-o", "jsonpath={.items[*].metadata.name}"],
        capture_output=True, text=True, shell=_SHELL,
    )
    node_names = nodes_out.stdout.split()
    if len(node_names) < 2:
        return False, (f"cluster has {len(node_names)} node(s) -- the Node Failure scenario needs 2 "
                        f"(re-apply with -var worker_node_count=1, see infra/terraform/local)")

    job_out = subprocess.run(
        ["kubectl", "get", f"job/{NODE_FAILURE_JOB_NAME}", "-o",
         "jsonpath={.status.startTime} "
         "{.spec.template.spec.containers[0].env[?(@.name=='CASCADE_GENERATOR_MAX_SEQ')].value} "
         "{.status.succeeded}"],
        capture_output=True, text=True, shell=_SHELL,
    )
    parts = job_out.stdout.split()
    if len(parts) < 3 or parts[2] != "1":
        return False, (f"job/{NODE_FAILURE_JOB_NAME} has not completed successfully "
                        f"(raw kubectl output: {job_out.stdout!r})")
    start_time, expected_sent = parts[0], int(parts[1])

    landed = client.query(
        "SELECT count(*) FROM default.poc_data_quality_metrics "
        "WHERE metric_timestamp >= parseDateTimeBestEffort({start:String})",
        parameters={"start": start_time},
    ).result_rows[0][0]

    passed = landed == expected_sent
    return passed, (f"2-node cluster confirmed ({node_names}); job/{NODE_FAILURE_JOB_NAME} sent "
                     f"{expected_sent}, {landed} landed in poc_data_quality_metrics since job start "
                     f"({start_time}) -- continuity through the docker-stop "
                     f"{'HELD' if passed else 'BROKE'}")


def main():
    client = clickhouse_connect.get_client(host="localhost", port=8123)

    checks = [
        ("Column Drop Mutation (< 10ms)", check_column_drop_detection(client)),
        ("Gradient Scalar Drift (re-run of Slice 1)", check_gradient_scalar_drift_recited(client)),
        ("High-Volume Burst Latency (< 45ms)", check_burst_latency_under_load(client)),
        ("Node Failure Continuity", check_node_failure_continuity(client)),
    ]

    print(f"\n{'CRITERION':<44}{'RESULT':<8}DETAIL")
    print("-" * 140)
    all_passed = True
    for name, (passed, detail) in checks:
        status = "PASS" if passed else "FAIL"
        all_passed = all_passed and passed
        print(f"{name:<44}{status:<8}{detail}")
    print("-" * 140)
    print("PHASE 2 SLICE 5 CHAOS MATRIX: ALL SCENARIOS PASSED" if all_passed
          else "PHASE 2 SLICE 5 CHAOS MATRIX: ONE OR MORE SCENARIOS FAILED")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
