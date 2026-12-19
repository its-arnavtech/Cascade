# Self-contained (own requirements.txt) -- build with THIS directory as
# context, not the project root:
#   docker build -t cascade-sentinel-agent-resolution-layer:phase2-slice3 agent_resolution_layer/
FROM python:3.13-slim

WORKDIR /app

# CPU-only torch wheel first, from PyTorch's own index -- otherwise pip
# resolves a CUDA build that's several GB and never used here.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Preserve the agent_resolution_layer/ package structure under /app so
# the absolute `from agent_resolution_layer.x import y` imports resolve
# -- the build context is this directory itself, so a bare `COPY . .`
# would flatten everything straight into /app instead.
COPY . agent_resolution_layer/

# In-cluster runs set CASCADE_CLICKHOUSE_HOST=clickhouse, CASCADE_QDRANT_HOST=qdrant,
# and GOOGLE_API_KEY (Secret-backed, not a plain manifest value).
CMD ["python", "-u", "-m", "agent_resolution_layer.main"]
