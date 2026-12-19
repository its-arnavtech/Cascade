# Phase 1 (LOCAL) full cycle: terraform init/plan/apply on the kind module,
# build + kind-load the worker/generator images, deploy the k8s stack, open
# port-forward tunnels, run the Phase 0 worker + generator against them,
# run verify_phase1.py, then terraform destroy (unless -KeepCluster).
#
# Prereqs: Docker Desktop running; terraform, kind, kubectl on PATH;
# .venv created per the Phase 0 instructions. Run from anywhere.

param(
    [switch]$KeepCluster,   # skip terraform destroy at the end
    [switch]$SkipRun        # infra only: no worker/generator/verify/destroy
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$tfDir = Join-Path $root "infra\terraform\local"
$py = Join-Path $root ".venv\Scripts\python.exe"
$logDir = Join-Path $root "run-phase1"
New-Item -ItemType Directory -Force $logDir | Out-Null

function Stop-Quietly($proc) {
    if ($null -ne $proc -and -not $proc.HasExited) {
        try { Stop-Process -Id $proc.Id -Force -Confirm:$false } catch {}
    }
}

# --- 1. Terraform ---------------------------------------------------------
terraform "-chdir=$tfDir" init -input=false
terraform "-chdir=$tfDir" plan -input=false -out=phase1-local.tfplan
if ($LASTEXITCODE -ne 0) { throw "terraform plan failed" }

$applyStart = (Get-Date).ToUniversalTime()
terraform "-chdir=$tfDir" apply -input=false phase1-local.tfplan
if ($LASTEXITCODE -ne 0) { throw "terraform apply failed" }
Write-Host "APPLY_TIMESTAMP_UTC=$($applyStart.ToString('o'))"

$context = terraform "-chdir=$tfDir" output -raw kubectl_context
$clusterName = terraform "-chdir=$tfDir" output -raw cluster_name

# --- 2. Build + load images (no registry) ---------------------------------
docker build -f (Join-Path $root "worker\Dockerfile") -t cascade-sentinel-worker:phase1 $root
if ($LASTEXITCODE -ne 0) { throw "worker image build failed" }
docker build -f (Join-Path $root "generator\Dockerfile") -t cascade-sentinel-generator:phase1 $root
if ($LASTEXITCODE -ne 0) { throw "generator image build failed" }
kind load docker-image cascade-sentinel-worker:phase1 cascade-sentinel-generator:phase1 --name $clusterName
if ($LASTEXITCODE -ne 0) { throw "kind load failed" }

# --- 3. Deploy the sandbox stack ------------------------------------------
kubectl --context $context apply -f (Join-Path $root "infra\k8s")
foreach ($app in "redpanda", "clickhouse", "qdrant") {
    kubectl --context $context rollout status deployment/$app --timeout=300s
    if ($LASTEXITCODE -ne 0) { throw "rollout failed: $app" }
}

if ($SkipRun) {
    Write-Host "Infra is up (context: $context). -SkipRun set, stopping here."
    exit 0
}

$worker = $null; $gen = $null; $pfRedpanda = $null; $pfClickhouse = $null
try {
    # --- 4. Port-forward tunnels (localhost:9092 / localhost:8123) --------
    # Redpanda's Service exposes an internal listener (9092, advertised as
    # redpanda:9092 for in-cluster pods -- see infra/k8s/redpanda.yaml) and
    # an external listener (9093, advertised as localhost:9093). The host
    # must forward onto the EXTERNAL port so post-bootstrap reconnects land
    # on an address the host can actually resolve.
    $pfRedpanda = Start-Process kubectl -ArgumentList "--context", $context, "port-forward", "svc/redpanda", "9092:9093" -PassThru -WindowStyle Hidden
    $pfClickhouse = Start-Process kubectl -ArgumentList "--context", $context, "port-forward", "svc/clickhouse", "8123:8123" -PassThru -WindowStyle Hidden
    Start-Sleep -Seconds 5

    # --- 5. Worker + generator (Phase 0 code, unmodified behavior) --------
    $workerLog = Join-Path $logDir "worker.log"
    $genLog = Join-Path $logDir "generator.log"
    $worker = Start-Process $py -ArgumentList "-u", "-m", "worker.main" -WorkingDirectory $root `
        -RedirectStandardOutput $workerLog -RedirectStandardError (Join-Path $logDir "worker.err.log") `
        -PassThru -WindowStyle Hidden
    Start-Sleep -Seconds 5
    $gen = Start-Process $py -ArgumentList "-u", "generator/synthetic_generator.py" -WorkingDirectory $root `
        -RedirectStandardOutput $genLog -RedirectStandardError (Join-Path $logDir "generator.err.log") `
        -PassThru -WindowStyle Hidden

    # Let the generator run well past seq 550 (the corruption window), then stop it.
    $deadline = (Get-Date).AddSeconds(90)
    while ((Get-Date) -lt $deadline) {
        if ((Test-Path $genLog) -and (Select-String -Path $genLog -Pattern "\[seq=700\]" -Quiet)) { break }
        Start-Sleep -Milliseconds 500
    }
    Stop-Quietly $gen
    if (-not (Select-String -Path $genLog -Pattern "\[seq=700\]" -Quiet)) { throw "generator never reached seq 700; see $genLog" }

    # Wait for the worker to drain the topic (all 50 corrupted records seen).
    $deadline = (Get-Date).AddSeconds(60)
    while ((Get-Date) -lt $deadline) {
        if (Select-String -Path $workerLog -Pattern "invalid=50" -Quiet) { break }
        Start-Sleep -Milliseconds 500
    }
    if (-not (Select-String -Path $workerLog -Pattern "invalid=50" -Quiet)) { throw "worker never reported invalid=50; see $workerLog" }
    Start-Sleep -Seconds 2   # one extra sink flush interval

    Write-Host "--- worker anomaly line ---"
    Select-String -Path $workerLog -Pattern "\[ANOMALY\]" | ForEach-Object { $_.Line }

    # --- 6. Verify ---------------------------------------------------------
    & $py (Join-Path $root "verification\verify_phase1.py")
    $verifyExit = $LASTEXITCODE
}
finally {
    # --- 7. Teardown --------------------------------------------------------
    Stop-Quietly $worker
    Stop-Quietly $gen
    Stop-Quietly $pfRedpanda
    Stop-Quietly $pfClickhouse
}

if (-not $KeepCluster) {
    terraform "-chdir=$tfDir" destroy -auto-approve
    if ($LASTEXITCODE -ne 0) { throw "terraform destroy failed" }
    $destroyEnd = (Get-Date).ToUniversalTime()
    Write-Host "DESTROY_TIMESTAMP_UTC=$($destroyEnd.ToString('o'))"
    $lifetime = $destroyEnd - $applyStart
    Write-Host ("Sandbox lifetime (apply -> destroy): {0:hh\:mm\:ss} -- Resource Governance window closed." -f $lifetime)
}
else {
    Write-Host "-KeepCluster set: cluster left running (context: $context). Destroy later with:"
    Write-Host "  terraform -chdir=$tfDir destroy -auto-approve"
}

exit $verifyExit
