"""
Anomaly Event Publisher -- Statistical Drift Engine
(PDD Section 2 -- Cascade Data Sentinel, Phase 2 Slice 2)

Publishes one small event to 'cascade.anomalies.v1' per evaluation cycle
that flags drift_detected=true, in addition to (not instead of) the
existing drift_engine_metrics write.
"""

import json
import os
import uuid
from datetime import datetime, timezone

from kafka import KafkaProducer

ANOMALY_TOPIC = "cascade.anomalies.v1"
PIPELINE_ID = "retail_billing_stream"
FAULTY_NODE = "cascade_sentinel_worker"  # the lineage graph's observability-engine node


class AnomalyPublisher:
    def __init__(self, broker=None):
        broker = broker or os.environ.get("CASCADE_BROKER", "localhost:9092")
        self.producer = KafkaProducer(
            bootstrap_servers=broker,
            value_serializer=lambda v: json.dumps(v).encode("utf-8"),
        )

    def publish(self, field_name: str, psi_value: float, ks_statistic: float, ks_p_value: float):
        event = {
            "incident_id": str(uuid.uuid4()),
            "pipeline_id": PIPELINE_ID,
            "faulty_node": FAULTY_NODE,
            "source_service": "statistical-drift-engine",
            "error_type": None,
            "detail": {
                "field_name": field_name,
                "psi_value": psi_value,
                "ks_statistic": ks_statistic,
                "ks_p_value": ks_p_value,
            },
            "detected_at": datetime.now(timezone.utc).isoformat(),
        }
        self.producer.send(ANOMALY_TOPIC, value=event)
        return event["incident_id"]

    def close(self):
        self.producer.flush()
        self.producer.close()
