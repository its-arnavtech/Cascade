# Build from the project root: docker build -f contract_validation_daemon/Dockerfile -t cascade-sentinel-contract-validation-daemon:phase2-slice1 .
FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY contract_validation_daemon/ contract_validation_daemon/

# In-cluster runs set CASCADE_BROKER=redpanda:9092 CASCADE_CLICKHOUSE_HOST=clickhouse.
CMD ["python", "-u", "-m", "contract_validation_daemon.main"]
