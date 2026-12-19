"""
Synthetic Event Generator
(POC doc, Section 4 -- Cascade Data Sentinel; Phase 2 Slice 1 adds the
Gradient Scalar Drift Profile chaos scenario)

Streams mock retail checkout events onto 'retail.transactions.v1' every
10ms. At sequence #500, injects 50 consecutive corrupted messages that
carry BOTH failure types at once (structural + semantic) -- this is what
makes the validator's Anomalous Capture Rate criterion land on exactly
one error_type across all 50 records. See validator.py's docstring and
test_structural_and_semantic_corruption_reports_type_mismatch_first for
why that's the expected behavior, not a bug.

Immediately after that corruption window, a second, unrelated chaos
scenario begins: the Gradient Scalar Drift Profile. Unlike the
corruption window (an instant, sustained break), this ramps revenue's
mean up ~35% gradually over DRIFT_RAMP_COUNT messages, then holds at the
new steady state -- a genuine gradient for the Statistical Drift Engine's
PSI/KS checks to detect, not a single outlier the contract validator
would catch instead.

Phase 2 Slice 2: if CASCADE_GATEWAY_URL is set, events are POSTed to the
Inbound Gateway's /ingest endpoint instead of produced directly to
Kafka -- unset (the default), this is byte-for-byte the same direct-
producer behavior as Phase 0/1/Slice 1, so the existing host-driven
flows (phase1-up.ps1) are untouched.

Phase 2 Slice 5 adds a third, distinct chaos scenario: Column Drop
Mutation. Unlike the structural corruption window above (customer_id
present but wrong TYPE), this window removes a required field from the
payload ENTIRELY -- hitting the YAML contract's "required field missing"
branch (MissingField_currency) instead of the "wrong type" branch. It
starts well after the drift ramp settles so it doesn't perturb that
window's detection.
"""

import json
import os
import random
import time
import uuid
from datetime import datetime, timezone

from kafka import KafkaProducer

TOPIC = "retail.transactions.v1"
# Phase 1 in-cluster runs override the hostname (e.g. redpanda:9092);
# the default preserves the Phase 0 local behavior.
BROKER = os.environ.get("CASCADE_BROKER", "localhost:9092")
# Phase 2 Slice 2: route through the Inbound Gateway instead of producing
# directly to Kafka. Unset by default -- opt-in per deployment.
GATEWAY_URL = os.environ.get("CASCADE_GATEWAY_URL")
CORRUPTION_START_SEQ = 500
CORRUPTION_COUNT = 50
LOOP_INTERVAL_SECONDS = 0.01  # 10ms, per Section 4

# Gradient Scalar Drift Profile (PDD chaos scenario, Phase 2 Slice 1):
# starts right after the structural corruption window ends, so the two
# scenarios never overlap.
DRIFT_START_SEQ = CORRUPTION_START_SEQ + CORRUPTION_COUNT  # 550
DRIFT_RAMP_COUNT = 300      # messages over which the ramp completes
DRIFT_MEAN_INCREASE_PCT = 0.35  # target ~35% mean increase once fully ramped

# Column Drop Mutation (PDD chaos scenario, Phase 2 Slice 5): starts at
# 900, comfortably after the drift ramp completes at 850, so the two
# scenarios never overlap.
COLUMN_DROP_START_SEQ = 900
COLUMN_DROP_COUNT = 20
COLUMN_DROP_FIELD = "currency"


def build_nominal_event(seq: int) -> dict:
    return {
        "event_id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "producer_service": "checkout-service-v2",
        "payload": {
            "transaction_id": f"TXN-{100000 + seq}",
            "customer_id": f"CUST-{40000 + seq}",
            "revenue": round(random.uniform(5.0, 500.0), 2),
            "currency": "USD",
            "items_count": random.randint(1, 8),
        },
    }


def corrupt_event(event: dict, seq: int) -> dict:
    event["payload"]["customer_id"] = [40000 + seq, 10]  # structural breakage
    event["payload"]["revenue"] = -999.00                # semantic SLA drift
    return event


def apply_gradient_drift(event: dict, seq: int) -> dict:
    """
    Linearly ramps revenue's mean up DRIFT_MEAN_INCREASE_PCT over
    DRIFT_RAMP_COUNT messages, then holds at the new, permanently-shifted
    steady state -- a gradual distribution shift, not an instant jump, so
    the Statistical Drift Engine's rolling window has something to
    actually detect ramping rather than a single outlier.
    """
    progress = min(1.0, max(0.0, (seq - DRIFT_START_SEQ) / DRIFT_RAMP_COUNT))
    multiplier = 1.0 + DRIFT_MEAN_INCREASE_PCT * progress
    event["payload"]["revenue"] = round(event["payload"]["revenue"] * multiplier, 2)
    return event


def drop_column_event(event: dict, field: str) -> dict:
    """Removes a required field entirely -- distinct from corrupt_event's
    wrong-TYPE breakage, this hits the contract's MissingField_X branch."""
    event["payload"].pop(field, None)
    return event


def main():
    producer = None
    http_session = None
    if GATEWAY_URL:
        import requests
        http_session = requests.Session()
    else:
        producer = KafkaProducer(
            bootstrap_servers=BROKER,
            value_serializer=lambda v: json.dumps(v).encode("utf-8"),
        )

    seq = 0
    corrupted_sent = 0
    column_drops_sent = 0
    # Optional bounded run (in-cluster Jobs need the container to exit on
    # its own to be marked Complete; interactive/host runs leave this
    # unset and stop via Ctrl+C exactly as before).
    max_seq_env = os.environ.get("CASCADE_GENERATOR_MAX_SEQ")
    max_seq = int(max_seq_env) if max_seq_env else None

    stop_desc = f"Stopping after seq={max_seq}." if max_seq is not None else "Ctrl+C to stop."
    target_desc = f"Inbound Gateway @ {GATEWAY_URL}" if GATEWAY_URL else f"'{TOPIC}' @ {BROKER}"
    print(f"Streaming to {target_desc}, every {LOOP_INTERVAL_SECONDS * 1000:.0f}ms. {stop_desc}")

    try:
        while max_seq is None or seq < max_seq:
            event = build_nominal_event(seq)
            if CORRUPTION_START_SEQ <= seq < CORRUPTION_START_SEQ + CORRUPTION_COUNT:
                event = corrupt_event(event, seq)
                corrupted_sent += 1
            elif COLUMN_DROP_START_SEQ <= seq < COLUMN_DROP_START_SEQ + COLUMN_DROP_COUNT:
                event = drop_column_event(event, COLUMN_DROP_FIELD)
                column_drops_sent += 1
            elif seq >= DRIFT_START_SEQ:
                event = apply_gradient_drift(event, seq)

            if http_session is not None:
                # Phase 2 Slice 5 fix: a node failure kills whatever's
                # scheduled on the failed node -- including inbound-gateway,
                # a normal app-tier pod that (by design) isn't pinned away
                # from it. Real client traffic doesn't die because a
                # backend pod is mid-reschedule; it retries. Without this,
                # a single connection-aborted POST during the failover
                # window crashed the whole job (backoffLimit=0), which was
                # never a real signal about continuity -- just an untested
                # client. Retry the same event until it lands so send
                # count stays an honest, exact match against what's
                # queryable afterward.
                retry_delay = 0.5
                while True:
                    try:
                        resp = http_session.post(GATEWAY_URL, json=event, timeout=5)
                        resp.raise_for_status()
                        break
                    except requests.exceptions.RequestException as exc:
                        print(f"[seq={seq}] POST failed ({exc}); retrying in {retry_delay:.1f}s")
                        time.sleep(retry_delay)
                        retry_delay = min(retry_delay * 2, 5.0)
            else:
                producer.send(TOPIC, value=event)

            if seq % 100 == 0:
                drift_progress = min(1.0, max(0.0, (seq - DRIFT_START_SEQ) / DRIFT_RAMP_COUNT)) if seq >= DRIFT_START_SEQ else 0.0
                print(f"[seq={seq}] sent (corrupted so far: {corrupted_sent}, drift ramp: {drift_progress * 100:.0f}%, "
                      f"column drops so far: {column_drops_sent})")

            seq += 1
            time.sleep(LOOP_INTERVAL_SECONDS)
        if max_seq is not None:
            print(f"\nReached max_seq={max_seq}. Total corrupted messages sent: {corrupted_sent}, "
                  f"column drops sent: {column_drops_sent}")
    except KeyboardInterrupt:
        print(f"\nStopped at seq={seq}. Total corrupted messages sent: {corrupted_sent}, "
              f"column drops sent: {column_drops_sent}")
    finally:
        if producer is not None:
            producer.flush()
            producer.close()
        if http_session is not None:
            http_session.close()


if __name__ == "__main__":
    main()
