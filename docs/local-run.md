# Run Cascade on Windows

Run these commands from PowerShell 7. The platform uses a local kind cluster named `cascade` and the included Sock Shop workload. Docker builds the platform images and the Command Center frontend. Python and Node.js on the host are used for development and test commands.

## 1. Prepare the tools

Start Docker Desktop in Linux containers mode. Allocate at least 8 GiB to Docker Desktop or its WSL 2 VM for the full stack. Install any missing tools with WinGet, then open a fresh PowerShell window so its PATH includes the new commands.

```powershell
winget install --id Docker.DockerDesktop -e
winget install --id Microsoft.PowerShell -e
winget install --id Kubernetes.kind -e
winget install --id Kubernetes.kubectl -e --version 1.34.1
winget install --id Helm.Helm -e
winget install --id astral-sh.uv -e
```

```powershell
Set-Location C:\Cascade
Set-ExecutionPolicy -Scope Process Bypass -Force
docker info --format '{{.OSType}}'
kind version
kubectl version --client
helm version --short
uv --version
```

Docker should print `linux`. The run below uses a Kubernetes 1.34.0 node image and a kubectl client in the 1.34 series. [kind quick start](https://kind.sigs.k8s.io/docs/user/quick-start/) · [Helm installation](https://helm.sh/docs/intro/install/)

## 2. Run the Python tests

Create the virtual environment once. If `.venv` already contains Python 3.12, reuse it and start with the dependency installation.

```powershell
uv venv --python 3.12 --seed .venv
$requirements = Get-ChildItem .\services -Filter requirements.txt -Recurse |
    ForEach-Object { '-r'; $_.FullName }
uv pip install --python .\.venv\Scripts\python.exe pytest ruff==0.11.13 pyyaml @requirements
.\.venv\Scripts\python.exe -m pytest tests -q
.\.venv\Scripts\python.exe -m ruff check services tests
```

The main suite contains 219 tests. The separate `cascade-sentinel` prototype has its own tests and its own [README](../cascade-sentinel/README.md).

## 3. Start kind and deploy Sock Shop

Create the cluster once. Once it exists, start at `kubectl config use-context` to reuse it.

```powershell
kind create cluster --name cascade --image kindest/node:v1.34.0 --wait 180s
kubectl config use-context kind-cascade
kubectl get nodes
.\scripts\deploy-targets.ps1
```

The Sock Shop script waits for the app and its load generator. Add Prometheus for the full telemetry demo. The release name `prometheus-stack` supplies the service DNS name expected by `observation-service`.

```powershell
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update
helm upgrade --install prometheus-stack prometheus-community/kube-prometheus-stack `
    --version 96.3.0 --kube-context kind-cascade --namespace monitoring --create-namespace `
    --set grafana.enabled=false --set alertmanager.enabled=false `
    --set kubeEtcd.enabled=false --set kubeControllerManager.enabled=false `
    --set kubeScheduler.enabled=false --set kubeProxy.enabled=false --timeout 5m
kubectl -n monitoring rollout status statefulset/prometheus-prometheus-stack-kube-prom-prometheus --timeout=300s
```

If the StatefulSet is still being created, run `kubectl -n monitoring get statefulsets` and repeat the rollout check once it appears. Sock Shop can provide Kubernetes pod-readiness telemetry through the fallback path even while Prometheus is starting.

## 4. Deploy Cascade and open the Command Center

```powershell
.\scripts\deploy.ps1
kubectl -n cascade-system get deployments
```

The first run downloads base images and builds 24 local images. The rollout includes 23 FastAPI services, the Command Center web UI, and three data stores. The script initializes Redpanda topics, the ClickHouse schema, and Qdrant collections before deploying the platform services.

```powershell
kubectl --context kind-cascade -n cascade-system port-forward svc/command-center 18300:8030
```

Keep the port-forward open and visit [Command Center](http://localhost:18300). Run the remaining commands in another PowerShell window from `C:\Cascade`. Use `Ctrl+C` in the port-forward window before running `demo-final.ps1`, which uses the same port by default.

## 5. Verify the platform

```powershell
Set-Location C:\Cascade
Set-ExecutionPolicy -Scope Process Bypass -Force
.\scripts\accept-all.ps1
.\scripts\demo-final.ps1
```

The acceptance suite checks telemetry, storage and memory, anomaly detection, knowledge retrieval, agents, dry-run chaos, remediation, Autopilot, scheduler, durability configuration, and the Command Center. It saves per-area results under `run-output`.

The following queries show the data flowing through Redpanda and ClickHouse after acceptance.

```powershell
kubectl -n cascade-system exec deployment/redpanda -- rpk -X brokers=localhost:9092 topic list
kubectl -n cascade-system exec deployment/clickhouse -- clickhouse-client --query 'SELECT source_topic, count() FROM cascade.telemetry_events GROUP BY source_topic'
kubectl -n cascade-system exec deployment/clickhouse -- clickhouse-client --query 'SELECT count() FROM cascade.telemetry_feature_windows'
kubectl -n cascade-system exec deployment/clickhouse -- clickhouse-client --query 'SELECT count() FROM cascade.anomaly_events'
```

## 6. Verify live recovery on the local cluster

```powershell
kubectl config use-context kind-cascade
.\scripts\install-chaos-mesh.ps1 -ConfirmLocalKind
.\scripts\demo-real-chaos.ps1 -ConfirmLocalKind -TargetService catalogue -DurationSeconds 25
```

The demo uses the platform's approval and dry-run checks before applying one Chaos Mesh pod kill against Sock Shop's `catalogue` deployment. It verifies pod replacement and a ready deployment, then counts Redpanda telemetry rows ingested into ClickHouse within the live fault window. The script removes the experiment resource and restores the executor's default flags. [Chaos Mesh containerd configuration](https://chaos-mesh.org/docs/production-installation-using-helm/)

To verify live, policy-gated remediation as well, restart the same demo deployment through the approved remediation workflow.

```powershell
.\scripts\demo-real-remediation.ps1 -ConfirmLocalKind
```

## Stop or reopen the demo

Stop a foreground port-forward with `Ctrl+C`. To reopen the demo later, start Docker Desktop, select `kind-cascade`, and run the Command Center port-forward again. Deleting the local cluster with `kind delete cluster --name cascade` removes its workloads and stored demo data.

## Optional Cascade Data Sentinel Phase 0 demo

The local Sentinel prototype uses its own Compose stack. These commands publish the databases and broker on IPv4 loopback and configure the broker to advertise the same address to its Python clients.

```powershell
Set-Location C:\Cascade\cascade-sentinel
if (-not (Test-Path ..\.venv\sentinel-audit\Scripts\python.exe)) {
    uv venv --python 3.12 ..\.venv\sentinel-audit
}
uv pip install --python ..\.venv\sentinel-audit\Scripts\python.exe -r requirements.txt
..\.venv\sentinel-audit\Scripts\python.exe -m pytest tests -q
$override = Join-Path $env:TEMP 'cascade-sentinel-audit.compose.yaml'
@'
services:
  redpanda:
    command:
      - redpanda
      - start
      - --smp=1
      - --overprovisioned
      - --node-id=0
      - --kafka-addr=PLAINTEXT://0.0.0.0:9092
      - --advertise-kafka-addr=PLAINTEXT://127.0.0.1:9092
    ports: !override
      - 127.0.0.1:9092:9092
  clickhouse:
    ports: !override
      - 127.0.0.1:8123:8123
  qdrant:
    ports: !override
      - 127.0.0.1:6333:6333
'@ | Set-Content -LiteralPath $override
docker compose --project-name cascade-sentinel-audit -f docker-compose.yml -f $override up -d --wait
Invoke-WebRequest http://localhost:8123/ping -MaximumRetryCount 8 -RetryIntervalSec 2
$env:CASCADE_BROKER = '127.0.0.1:9092'
..\.venv\sentinel-audit\Scripts\python.exe -u -m worker.main
```

Once the worker prints `Worker consuming`, leave it running. In a second PowerShell window, generate 600 messages. Wait for the worker to print `[processed=600] invalid=50` before running the verifier.

```powershell
Set-Location C:\Cascade\cascade-sentinel
$env:CASCADE_BROKER = '127.0.0.1:9092'
$env:CASCADE_GENERATOR_MAX_SEQ = '600'
..\.venv\sentinel-audit\Scripts\python.exe -u generator/synthetic_generator.py
..\.venv\sentinel-audit\Scripts\python.exe verification/verify_poc.py
```

Expect `PHASE 0: ALL CRITERIA PASSED`. Stop the worker with `Ctrl+C`, then stop and remove the demo containers with `docker compose --project-name cascade-sentinel-audit -f docker-compose.yml -f "$env:TEMP/cascade-sentinel-audit.compose.yaml" down`.
