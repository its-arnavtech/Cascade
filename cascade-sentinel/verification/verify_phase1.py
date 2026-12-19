"""
Phase 1 Verification -- LOCAL kind sandbox
(POC doc Section 8 -- Phase 1 criteria, adapted for the zero-cost local
pivot; the Azure/AKS variant of this file's criteria lives in git history
and returns when infra/terraform/azure wakes up)

Run this AFTER:
  1. terraform apply has completed in infra/terraform/local
  2. infra/k8s manifests are applied and pods are Ready
  3. kubectl port-forward tunnels for redpanda (9092) and clickhouse (8123)
     are up (scripts/phase1-up.ps1 does all of the above)
  4. the Phase 0 worker + generator have run past seq 550 against the
     tunnels, exactly like the local Docker Compose run

Checks:
  1. Terraform Apply Parity   -- `terraform plan -detailed-exitcode` reports
     zero pending changes (the applied infra matches the code, no drift)
  2. Resource Governance      -- exactly 1 node, and sandbox age (now minus
     the module's time_static apply timestamp) stays under the lifetime
     bound; phase1-up.ps1 logs the terraform destroy timestamp to close
     the apply->destroy window
  3-5. The three Phase 0 criteria, unchanged, measured against the
     kind-hosted Redpanda/ClickHouse instead of Docker Compose
"""

import json
import os
import subprocess
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import clickhouse_connect

from verification.verify_poc import (
    check_validation_latency,
    check_anomalous_capture_rate,
    check_lineage_resolution,
)

TERRAFORM_DIR = os.path.join(os.path.dirname(__file__), "..", "infra", "terraform", "local")
EXPECTED_NODE_COUNT = 1
LIFETIME_BOUND_HOURS = 4.0

_SHELL = os.name == "nt"


def _terraform_output(name: str) -> str:
    out = subprocess.run(
        ["terraform", f"-chdir={TERRAFORM_DIR}", "output", "-raw", name],
        capture_output=True, text=True, check=True,
    )
    return out.stdout.strip()


def check_apply_parity() -> tuple[bool, str]:
    result = subprocess.run(
        ["terraform", f"-chdir={TERRAFORM_DIR}", "plan",
         "-detailed-exitcode", "-input=false", "-lock=false", "-no-color"],
        capture_output=True, text=True,
    )
    # -detailed-exitcode: 0 = no changes, 1 = error, 2 = changes pending
    if result.returncode == 0:
        return True, "terraform plan reports no pending changes (applied infra == code)"
    if result.returncode == 2:
        return False, "terraform plan reports drift/pending changes -- apply and code disagree"
    tail = (result.stderr or result.stdout).strip().splitlines()
    return False, f"terraform plan errored: {tail[-1] if tail else 'unknown error'}"


def check_resource_governance() -> tuple[bool, str]:
    context = _terraform_output("kubectl_context")

    nodes = json.loads(subprocess.run(
        ["kubectl", "--context", context, "get", "nodes", "-o", "json"],
        capture_output=True, text=True, check=True, shell=_SHELL,
    ).stdout)["items"]
    node_count = len(nodes)

    provisioned_at = datetime.fromisoformat(_terraform_output("provisioned_at"))
    age_hours = (datetime.now(timezone.utc) - provisioned_at).total_seconds() / 3600.0

    passed = node_count == EXPECTED_NODE_COUNT and 0 <= age_hours < LIFETIME_BOUND_HOURS
    return passed, (f"nodes = {node_count} (expected {EXPECTED_NODE_COUNT}), "
                    f"sandbox age = {age_hours:.2f}h (bound < {LIFETIME_BOUND_HOURS:.0f}h)")


def main():
    client = clickhouse_connect.get_client(host="localhost", port=8123)

    checks = [
        ("Terraform Apply Parity", check_apply_parity()),
        ("Resource Governance", check_resource_governance()),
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
    print("PHASE 1: ALL CRITERIA PASSED" if all_passed else "PHASE 1: ONE OR MORE CRITERIA FAILED")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
