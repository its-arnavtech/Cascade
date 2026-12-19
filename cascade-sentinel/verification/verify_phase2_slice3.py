"""
Phase 2, Slice 3 Verification
(PDD Section 2 -- Cascade Data Sentinel)

Run this AFTER: the Slice 2 stack is deployed and has processed a real
generator run through both existing corruption windows (see
verify_phase2_slice2.py's prerequisites -- this reuses that same
incident history, it does not re-trigger the generator itself);
infra/k8s/jobs/seed-qdrant-job.yaml has completed; the
`gemini-api-key` Secret exists; and agent-resolution-layer is deployed
and running.

The agent works asynchronously (polls every 5s, each incident involves
real Gemini calls that take a few seconds), so this polls
agent_recommendations with a timeout rather than checking once.

Checks:
  1. Recommendation References Correct Incident -- at least one
     agent_recommendations row exists whose (incident_id, pipeline_id)
     matches a real lineage_incident_log row (join check, not just "a
     row exists somewhere").
  2. Requires Approval Always True -- zero rows in agent_recommendations
     have requires_approval != 1, across ALL rows, not just the new one.
"""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import clickhouse_connect

WAIT_TIMEOUT_SECONDS = 120
POLL_INTERVAL_SECONDS = 5


def _wait_for_recommendation(client):
    """Polls until a joined (agent_recommendations x lineage_incident_log) row
    appears or the timeout elapses. Returns (row_or_none, last_seen_total_count)."""
    deadline = time.time() + WAIT_TIMEOUT_SECONDS
    last_count = 0
    while time.time() < deadline:
        result = client.query(
            "SELECT ar.incident_id, ar.pipeline_id AS rec_pipeline_id, "
            "li.pipeline_id AS incident_pipeline_id "
            "FROM default.agent_recommendations ar "
            "INNER JOIN default.lineage_incident_log li ON ar.incident_id = li.incident_id "
            "WHERE ar.pipeline_id = li.pipeline_id "
            "LIMIT 1"
        )
        if result.result_rows:
            return result.result_rows[0], None
        last_count = client.query("SELECT count(*) FROM default.agent_recommendations").result_rows[0][0]
        time.sleep(POLL_INTERVAL_SECONDS)
    return None, last_count


def check_recommendation_references_correct_incident(client) -> tuple:
    row, last_count = _wait_for_recommendation(client)
    if row is None:
        return False, (f"no matching agent_recommendations row (joined on incident_id, "
                        f"pipeline_id) appeared within {WAIT_TIMEOUT_SECONDS}s "
                        f"(agent_recommendations had {last_count} row(s) total)")
    incident_id, rec_pipeline_id, incident_pipeline_id = row
    return True, (f"incident_id={incident_id} pipeline_id={rec_pipeline_id} "
                  f"matches lineage_incident_log's pipeline_id={incident_pipeline_id}")


def check_requires_approval_always_true(client) -> tuple:
    result = client.query(
        "SELECT count(*) FROM default.agent_recommendations WHERE requires_approval != 1"
    )
    violations = result.result_rows[0][0]
    total = client.query("SELECT count(*) FROM default.agent_recommendations").result_rows[0][0]
    passed = violations == 0
    return passed, f"{violations} of {total} agent_recommendations row(s) have requires_approval != 1 (expected 0)"


def main():
    client = clickhouse_connect.get_client(host="localhost", port=8123)

    checks = [
        ("Recommendation References Correct Incident", check_recommendation_references_correct_incident(client)),
        ("Requires Approval Always True", check_requires_approval_always_true(client)),
    ]

    print(f"\n{'CRITERION':<42}{'RESULT':<8}DETAIL")
    print("-" * 110)
    all_passed = True
    for name, (passed, detail) in checks:
        status = "PASS" if passed else "FAIL"
        all_passed = all_passed and passed
        print(f"{name:<42}{status:<8}{detail}")
    print("-" * 110)
    print("PHASE 2 SLICE 3: ALL CRITERIA PASSED" if all_passed else "PHASE 2 SLICE 3: ONE OR MORE CRITERIA FAILED")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
