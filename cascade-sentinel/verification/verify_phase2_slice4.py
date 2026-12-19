"""
Phase 2, Slice 4 Verification
(PDD Section 2 -- Cascade Data Sentinel)

Run this AFTER: the full Slice 1-3 stack is deployed and has real data
(a generator run plus at least one agent_recommendations row), and
command-center-api-gateway is deployed and port-forwarded to
localhost:8090.

Every check hits the gateway directly over real HTTP (not through the
UI) and cross-checks the response against a direct ClickHouse query --
that's what "no mock/hardcoded JSON" actually means to verify, not just
assert.

Checks:
  1. Metrics Trends Matches ClickHouse -- GET /metrics/trends' validation
     bucket totals sum to the same count() ClickHouse itself reports for
     poc_data_quality_metrics.
  2. Lineage Incidents Matches ClickHouse -- GET /lineage/incidents count
     matches min(real row count, the endpoint's LIMIT 100).
  3. Recommendations Matches ClickHouse -- same shape of check against
     agent_recommendations.
  4. Approve Persists + No Destructive Side Effect -- picks a real,
     currently-unapproved incident, calls POST
     /recommendations/{id}/approve, confirms a real row lands in
     remediation_approvals, and confirms poc_data_quality_metrics' row
     count is bit-for-bit unchanged by the call.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import clickhouse_connect
import requests

GATEWAY_URL = os.environ.get("CASCADE_COMMAND_CENTER_URL", "http://localhost:8090")
LIST_LIMIT = 100  # matches the LIMIT in each gateway list endpoint


def check_metrics_trends_matches_clickhouse(client) -> tuple:
    resp = requests.get(f"{GATEWAY_URL}/metrics/trends", timeout=10)
    if resp.status_code != 200:
        return False, f"GET /metrics/trends returned {resp.status_code}: {resp.text[:200]}"
    data = resp.json()
    validation_trends = data.get("validation_trends", [])
    endpoint_total = sum(int(row.get("total_count", 0)) for row in validation_trends)

    real_total = client.query("SELECT count(*) FROM default.poc_data_quality_metrics").result_rows[0][0]

    passed = endpoint_total == real_total and real_total > 0
    return passed, f"endpoint bucket totals sum to {endpoint_total}, ClickHouse count() reports {real_total}"


def check_lineage_incidents_matches_clickhouse(client) -> tuple:
    resp = requests.get(f"{GATEWAY_URL}/lineage/incidents", timeout=10)
    if resp.status_code != 200:
        return False, f"GET /lineage/incidents returned {resp.status_code}: {resp.text[:200]}"
    data = resp.json()
    incidents = data.get("incidents", [])

    real_total = client.query("SELECT count(*) FROM default.lineage_incident_log").result_rows[0][0]
    expected = min(real_total, LIST_LIMIT)

    passed = len(incidents) == expected and expected > 0
    return passed, (f"endpoint returned {len(incidents)} incident(s), "
                     f"expected min(real count={real_total}, limit={LIST_LIMIT})={expected}")


def check_recommendations_matches_clickhouse(client) -> tuple:
    resp = requests.get(f"{GATEWAY_URL}/recommendations", timeout=10)
    if resp.status_code != 200:
        return False, f"GET /recommendations returned {resp.status_code}: {resp.text[:200]}"
    data = resp.json()
    recs = data.get("recommendations", [])

    real_total = client.query("SELECT count(*) FROM default.agent_recommendations").result_rows[0][0]
    expected = min(real_total, LIST_LIMIT)

    passed = len(recs) == expected and expected > 0
    return passed, (f"endpoint returned {len(recs)} recommendation(s), "
                     f"expected min(real count={real_total}, limit={LIST_LIMIT})={expected}")


def check_approve_persists_and_is_nondestructive(client) -> tuple:
    unapproved = client.query(
        "SELECT ar.incident_id FROM default.agent_recommendations ar "
        "LEFT JOIN default.remediation_approvals ra ON ar.incident_id = ra.incident_id "
        "WHERE ra.incident_id = '' LIMIT 1"
    ).result_rows
    if not unapproved:
        return False, "no unapproved agent_recommendations row available to test against"
    incident_id = unapproved[0][0]

    before_metrics = client.query("SELECT count(*) FROM default.poc_data_quality_metrics").result_rows[0][0]
    before_approvals = client.query(
        "SELECT count(*) FROM default.remediation_approvals WHERE incident_id = {id:String}",
        parameters={"id": incident_id},
    ).result_rows[0][0]

    resp = requests.post(
        f"{GATEWAY_URL}/recommendations/{incident_id}/approve",
        json={"approved_by": "verify_phase2_slice4"},
        timeout=10,
    )
    if resp.status_code != 200:
        return False, f"POST .../approve returned {resp.status_code}: {resp.text[:200]}"

    after_metrics = client.query("SELECT count(*) FROM default.poc_data_quality_metrics").result_rows[0][0]
    after_approvals = client.query(
        "SELECT count(*) FROM default.remediation_approvals WHERE incident_id = {id:String}",
        parameters={"id": incident_id},
    ).result_rows[0][0]

    approval_persisted = after_approvals == before_approvals + 1
    no_side_effect = after_metrics == before_metrics

    passed = approval_persisted and no_side_effect
    return passed, (f"incident_id={incident_id}: remediation_approvals rows {before_approvals}->{after_approvals} "
                     f"(persisted={approval_persisted}); poc_data_quality_metrics count "
                     f"{before_metrics}->{after_metrics} (unchanged={no_side_effect}, no destructive side effect)")


def main():
    client = clickhouse_connect.get_client(host="localhost", port=8123)

    checks = [
        ("Metrics Trends Matches ClickHouse", check_metrics_trends_matches_clickhouse(client)),
        ("Lineage Incidents Matches ClickHouse", check_lineage_incidents_matches_clickhouse(client)),
        ("Recommendations Matches ClickHouse", check_recommendations_matches_clickhouse(client)),
        ("Approve Persists + No Destructive Side Effect", check_approve_persists_and_is_nondestructive(client)),
    ]

    print(f"\n{'CRITERION':<46}{'RESULT':<8}DETAIL")
    print("-" * 130)
    all_passed = True
    for name, (passed, detail) in checks:
        status = "PASS" if passed else "FAIL"
        all_passed = all_passed and passed
        print(f"{name:<46}{status:<8}{detail}")
    print("-" * 130)
    print("PHASE 2 SLICE 4: ALL CRITERIA PASSED" if all_passed else "PHASE 2 SLICE 4: ONE OR MORE CRITERIA FAILED")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
