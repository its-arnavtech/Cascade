"""
Inline Data Contract Validation Mechanics
(POC doc, Section 5 -- Cascade Data Sentinel)

Intercepts a raw byte payload pulled off Redpanda, parses it, and checks
it against the retail transaction contract. Order matters: structural
checks (missing field, type mismatch) run before semantic checks (value
boundaries), and the function short-circuits on first failure. This is
why a message with BOTH a broken customer_id AND a negative revenue
value is recorded with error_type == "TypeMismatch_customer_id" -- the
type check catches it before the boundary check ever runs.
"""

import json
import time

EXPECTED_FIELDS = ["transaction_id", "customer_id", "revenue", "currency"]


def validate_contract_packet(record_bytes: bytes, contract_schema: dict | None = None) -> dict:
    """
    Validates streaming record payload bytes against an in-memory
    structural contract. Returns a dictionary of metrics to be shipped
    to ClickHouse.

    contract_schema is accepted for forward compatibility with the
    production Contract Validation Daemon (PDD Section 5), which loads
    schemas from the data-contract YAML at boot time. Phase 0 uses the
    fixed EXPECTED_FIELDS contract only.
    """
    metric_record = {
        "metric_timestamp": int(time.time()),
        "is_valid": 1,
        "error_type": "None",
        "latency_ms": 0.0,
    }

    start_time = time.perf_counter()
    try:
        data = json.loads(record_bytes.decode("utf-8"))
        payload = data.get("payload", {})

        # 1. Structural Schema Check
        for field in EXPECTED_FIELDS:
            if field not in payload:
                metric_record["is_valid"] = 0
                metric_record["error_type"] = f"MissingField_{field}"
                break

        # Type Check
        if metric_record["is_valid"] == 1:
            if not isinstance(payload.get("customer_id"), str):
                metric_record["is_valid"] = 0
                metric_record["error_type"] = "TypeMismatch_customer_id"

        # 2. Semantic Boundary Check
        if metric_record["is_valid"] == 1:
            if payload.get("revenue", 0) < 0:
                metric_record["is_valid"] = 0
                metric_record["error_type"] = "ValueBoundaryViolation_revenue"

    except Exception as e:
        metric_record["is_valid"] = 0
        metric_record["error_type"] = f"JSONParsingException_{str(e)}"

    metric_record["latency_ms"] = (time.perf_counter() - start_time) * 1000.0
    return metric_record
