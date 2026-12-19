# Build from the project root: docker build -f worker/Dockerfile -t cascade-sentinel-worker:phase1 .
FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY worker/ worker/

# In-cluster runs point these at the k8s services; defaults keep the
# Phase 0 localhost behavior.
#   CASCADE_BROKER=redpanda:9092  CASCADE_CLICKHOUSE_HOST=clickhouse
CMD ["python", "-u", "-m", "worker.main"]
