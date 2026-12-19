# Build from the project root: docker build -f lineage_graph_processor/Dockerfile -t cascade-sentinel-lineage-graph-processor:phase2-slice2 .
FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY lineage_graph_processor/ lineage_graph_processor/

# In-cluster runs set CASCADE_BROKER=redpanda:9092 CASCADE_CLICKHOUSE_HOST=clickhouse.
CMD ["python", "-u", "-m", "lineage_graph_processor.main"]
