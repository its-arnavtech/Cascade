"""
Anomaly Event Publisher -- Contract Validation Daemon
(PDD Section 2 -- Cascade Data Sentinel, Phase 2 Slice 2)

Publishes one small event to 'cascade.anomalies.v1' per contract
violation, in addition to (not instead of) the existing
poc_data_quality_metrics write. The Lineage Graph Processor consumes
this topic independently to compute blast radius per incident.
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

    def publish(self, error_type: str):
        event = {
            "incident_id": str(uuid.uuid4()),
            "pipeline_id": PIPELINE_ID,
            "faulty_node": FAULTY_NODE,
            "source_service": "contract-validation-daemon",
            "error_type": error_type,
            "detail": None,
            "detected_at": datetime.now(timezone.utc).isoformat(),
        }
        self.producer.send(ANOMALY_TOPIC, value=event)
        return event["incident_id"]

    def close(self):
        self.producer.flush()
        self.producer.close()
