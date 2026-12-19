"""
Inline Data Contract Validation Mechanics
(PDD Section 5 -- Cascade Data Sentinel, Phase 2 Slice 5)

Loads the retail_billing_stream data contract from
contracts/retail_billing_stream.yaml at import time and validates each
packet against it, instead of the Phase 0/1 hardcoded EXPECTED_FIELDS
list. Behavior is unchanged from Phase 0/1: structural checks (required
fields present, in contract order) run first, then per-field type
checks (in contract order), then value-boundary/constraint checks (in
contract order) -- the function still short-circuits on first failure.
This is still why a record with BOTH a broken customer_id type AND a
negative revenue value lands on error_type == "TypeMismatch_customer_id"
-- the type check still wins, now because customer_id appears before
revenue in the YAML, not because of a hardcoded special case.
"""

import json
import os
import time

import yaml

_CONTRACT_PATH = os.path.join(os.path.dirname(__file__), "contracts", "retail_billing_stream.yaml")


def load_contract(path: str = _CONTRACT_PATH) -> dict:
    with open(path, "r") as f:
        return yaml.safe_load(f)


CONTRACT = load_contract()
CONTRACT_FIELDS = CONTRACT["fields"]


def _type_ok(value, type_name: str) -> bool:
    if type_name == "string":
        return isinstance(value, str)
    if type_name == "float":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return True  # unknown type name in the contract: don't gate on it


def validate_contract_packet(record_bytes: bytes, contract_schema: dict | None = None) -> dict:
    """
    Validates streaming record payload bytes against the data contract.
    Returns a dictionary of metrics to be shipped to ClickHouse.

    contract_schema, if given, overrides the module-level contract loaded
    from YAML at import time (mainly for tests exercising a different
    contract without touching the file on disk).
    """
    fields = contract_schema["fields"] if contract_schema else CONTRACT_FIELDS

    metric_record = {
        "metric_timestamp": int(time.time()),
        "is_valid": 1,
        "error_type": "None",
        "latency_ms": 0.0,
        "event_id": "",
    }

    start_time = time.perf_counter()
    try:
        data = json.loads(record_bytes.decode("utf-8"))
        metric_record["event_id"] = data.get("event_id", "")
        payload = data.get("payload", {})

        # 1. Structural: required fields present, in contract order
        for field in fields:
            if field.get("required") and field["name"] not in payload:
                metric_record["is_valid"] = 0
                metric_record["error_type"] = f"MissingField_{field['name']}"
                break

        # 2. Type checks, in contract order
        if metric_record["is_valid"] == 1:
            for field in fields:
                if not _type_ok(payload.get(field["name"]), field.get("type")):
                    metric_record["is_valid"] = 0
                    metric_record["error_type"] = f"TypeMismatch_{field['name']}"
                    break

        # 3. Boundary/constraint checks, in contract order
        if metric_record["is_valid"] == 1:
            for field in fields:
                constraints = field.get("constraints") or {}
                if "min" not in constraints:
                    continue
                if payload.get(field["name"], 0) < constraints["min"]:
                    metric_record["is_valid"] = 0
                    metric_record["error_type"] = f"ValueBoundaryViolation_{field['name']}"
                    break

    except Exception as e:
        metric_record["is_valid"] = 0
        metric_record["error_type"] = f"JSONParsingException_{str(e)}"

    metric_record["latency_ms"] = (time.perf_counter() - start_time) * 1000.0
    return metric_record
