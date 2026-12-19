# Build from the project root: docker build -f generator/Dockerfile -t cascade-sentinel-generator:phase1 .
FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY generator/ generator/

# In-cluster runs set CASCADE_BROKER=redpanda:9092; default keeps the
# Phase 0 localhost behavior.
CMD ["python", "-u", "generator/synthetic_generator.py"]
