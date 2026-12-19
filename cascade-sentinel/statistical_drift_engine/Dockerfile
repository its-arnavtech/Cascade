# Build from the project root: docker build -f statistical_drift_engine/Dockerfile -t cascade-sentinel-statistical-drift-engine:phase2-slice1 .
FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY statistical_drift_engine/ statistical_drift_engine/

# In-cluster runs set CASCADE_BROKER=redpanda:9092 CASCADE_CLICKHOUSE_HOST=clickhouse.
CMD ["python", "-u", "-m", "statistical_drift_engine.main"]
