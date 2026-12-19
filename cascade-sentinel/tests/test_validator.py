import json
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from worker.validator import validate_contract_packet


def _packet(payload_overrides=None):
    payload = {
        "transaction_id": "TXN-908234",
        "customer_id": "CUST-40291",
        "revenue": 149.99,
        "currency": "USD",
        "items_count": 3,
    }
    if payload_overrides:
        payload.update(payload_overrides)
    envelope = {
        "event_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
        "timestamp": "2026-07-06T21:45:00Z",
        "producer_service": "checkout-service-v2",
        "payload": payload,
    }
    return json.dumps(envelope).encode("utf-8")


def test_nominal_packet_is_valid():
    result = validate_contract_packet(_packet())
    assert result["is_valid"] == 1
    assert result["error_type"] == "None"
    assert result["latency_ms"] >= 0


def test_missing_required_field():
    envelope = {
        "event_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
        "timestamp": "2026-07-06T21:45:00Z",
        "producer_service": "checkout-service-v2",
        "payload": {
            "transaction_id": "TXN-908234",
            "customer_id": "CUST-40291",
            "currency": "USD",
            # "revenue" deliberately omitted -- built directly, not via the
            # merge-based _packet() helper, since .update() can't remove a key
        },
    }
    result = validate_contract_packet(json.dumps(envelope).encode("utf-8"))
    assert result["is_valid"] == 0
    assert result["error_type"] == "MissingField_revenue"


def test_structural_and_semantic_corruption_reports_type_mismatch_first():
    """
    Mirrors the generator's injection behavior at seq 500-549: customer_id
    becomes a nested array AND revenue goes negative in the same message.
    The type check must short-circuit before the boundary check runs, so
    error_type must be exactly TypeMismatch_customer_id -- this is what
    the POC's Anomalous Capture Rate criterion checks for all 50 records.
    """
    payload = {
        "transaction_id": "TXN-908234",
        "customer_id": [40291, 10],
        "revenue": -999.00,
        "currency": "USD",
    }
    result = validate_contract_packet(_packet(payload))
    assert result["is_valid"] == 0
    assert result["error_type"] == "TypeMismatch_customer_id"


def test_semantic_drift_alone():
    payload = {
        "transaction_id": "TXN-908234",
        "customer_id": "CUST-40291",
        "revenue": -999.00,
        "currency": "USD",
    }
    result = validate_contract_packet(_packet(payload))
    assert result["is_valid"] == 0
    assert result["error_type"] == "ValueBoundaryViolation_revenue"


def test_malformed_json_is_caught():
    result = validate_contract_packet(b"{not valid json")
    assert result["is_valid"] == 0
    assert result["error_type"].startswith("JSONParsingException_")


def test_latency_is_well_under_15ms_for_a_single_packet():
    result = validate_contract_packet(_packet())
    assert result["latency_ms"] < 15.0
