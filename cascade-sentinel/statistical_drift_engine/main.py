"""
Statistical Drift Engine
(PDD Section 2 / Section 8 -- Cascade Data Sentinel, Phase 2 Slice 1)

Independent consumer group on 'retail.transactions.v1' -- reads the SAME
raw stream as the Contract Validation Daemon, in parallel, not chained
after it (PDD Section 2).

Maintains a fixed baseline reference window (the first BASELINE_SIZE
structurally-valid 'revenue' readings -- which, since the corruption
window starts at seq 500, lands exactly on the first 500 nominal
messages) and a rolling current window of the CURRENT_WINDOW_SIZE most
recent valid readings seen after that. Every EVAL_STRIDE new valid
readings once the current window is full, computes PSI and a two-sample
KS test between baseline and current, and writes one row to
drift_engine_metrics.

Messages that fail a basic numeric/non-negative sanity check on revenue
are excluded from both windows -- this engine measures distributional
drift in legitimate traffic, not contract violations, which are the
Contract Validation Daemon's job. The two concerns stay separate even
though both consumers see every message on the topic.

Phase 2 Slice 2 addition: every evaluation cycle that flags
drift_detected=true also publishes a small event to
'cascade.anomalies.v1' (see anomaly_publisher.py) for the Lineage Graph
Processor to pick up independently. This is additive -- the
drift_engine_metrics write below is unchanged.
"""

import json
import os
from collections import deque

from kafka import KafkaConsumer

from statistical_drift_engine.drift_metrics import (
    calculate_population_stability_index,
    execute_ks_distribution_test,
)
from statistical_drift_engine.clickhouse_sink import DriftMetricSink
from statistical_drift_engine.anomaly_publisher import AnomalyPublisher

TOPIC = "retail.transactions.v1"
BROKER = os.environ.get("CASCADE_BROKER", "localhost:9092")
GROUP_ID = "statistical-drift-engine"
FIELD_NAME = "revenue"

BASELINE_SIZE = 500
CURRENT_WINDOW_SIZE = 200
EVAL_STRIDE = 150
KS_SIGNIFICANCE_LEVEL = 0.01


def _extract_valid_revenue(payload: dict):
    """Best-effort numeric extraction. A corrupted/non-numeric/negative
    revenue is excluded rather than re-validated -- that duplication is
    the Contract Validation Daemon's job, not this engine's."""
    value = payload.get("revenue")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value < 0:
        return None
    return float(value)


def main():
    consumer = KafkaConsumer(
        TOPIC,
        bootstrap_servers=BROKER,
        auto_offset_reset="earliest",
        enable_auto_commit=True,
        group_id=GROUP_ID,
    )
    sink = DriftMetricSink()
    anomaly_publisher = AnomalyPublisher()

    baseline = []
    current_window = deque(maxlen=CURRENT_WINDOW_SIZE)
    since_last_eval = 0
    processed = 0
    evaluations = 0

    print(f"Statistical Drift Engine consuming '{TOPIC}' @ {BROKER} (group={GROUP_ID}). Ctrl+C to stop.")
    try:
        for message in consumer:
            processed += 1
            try:
                data = json.loads(message.value.decode("utf-8"))
                payload = data.get("payload", {})
            except Exception:
                payload = {}

            value = _extract_valid_revenue(payload)
            if value is not None:
                if len(baseline) < BASELINE_SIZE:
                    baseline.append(value)
                else:
                    current_window.append(value)
                    since_last_eval += 1
                    if len(current_window) == CURRENT_WINDOW_SIZE and since_last_eval >= EVAL_STRIDE:
                        since_last_eval = 0
                        evaluations += 1
                        psi = calculate_population_stability_index(baseline, list(current_window))
                        ks_stat, ks_p = execute_ks_distribution_test(baseline, list(current_window))
                        drift_detected = ks_p < KS_SIGNIFICANCE_LEVEL
                        sink.record(FIELD_NAME, psi, ks_stat, ks_p, drift_detected)
                        if drift_detected:
                            anomaly_publisher.publish(FIELD_NAME, psi, ks_stat, ks_p)
                        print(f"[EVAL #{evaluations}] field={FIELD_NAME} psi={psi:.4f} "
                              f"ks_stat={ks_stat:.4f} ks_p={ks_p:.6f} drift_detected={drift_detected}")

            if processed % 100 == 0:
                print(f"[processed={processed}] baseline={len(baseline)} current_window={len(current_window)}")
    except KeyboardInterrupt:
        print(f"\nStopped. processed={processed} evaluations={evaluations}")
    finally:
        sink.close()
        anomaly_publisher.close()
        consumer.close()


if __name__ == "__main__":
    main()
