param(
    [string]$ClusterName = "cascade",
    [string]$Namespace = "cascade-system",
    [switch]$SkipRemediationDeploy,
    [switch]$SkipNpmInstall
)

$ErrorActionPreference = "Stop"
$PortForwards = New-Object System.Collections.Generic.List[System.Diagnostics.Process]

function Write-Section { param([string]$Title) Write-Host ""; Write-Host "============================================================"; Write-Host $Title; Write-Host "============================================================" }
function Assert-NativeSuccess { param([string]$Description) if ($LASTEXITCODE -ne 0) { throw "$Description failed with exit code $LASTEXITCODE" } }
function Invoke-Checked { param([string]$Description, [scriptblock]$Command) Write-Host ""; Write-Host "---- $Description ----"; & $Command; Assert-NativeSuccess $Description }
function Invoke-Kubectl { param([string[]]$Arguments) $output = & kubectl @Arguments 2>&1; [pscustomobject]@{ Output = @($output); Text = ($output -join "`n"); ExitCode = $LASTEXITCODE } }
function Get-KubectlJson { param([string[]]$Arguments) $r = Invoke-Kubectl $Arguments; if ($r.ExitCode -ne 0 -or [string]::IsNullOrWhiteSpace($r.Text)) { return $null }; try { $r.Text | ConvertFrom-Json } catch { return $null } }
function Get-FreePort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    try { return $listener.LocalEndpoint.Port } finally { $listener.Stop() }
}
function Start-PortForward {
    param([string]$Service, [int]$LocalPort, [int]$RemotePort)
    $p = Start-Process -FilePath kubectl -ArgumentList @("-n", $Namespace, "port-forward", "svc/$Service", "$LocalPort`:$RemotePort") -WindowStyle Hidden -PassThru
    $script:PortForwards.Add($p) | Out-Null
    Start-Sleep -Seconds 3
    if ($p.HasExited) { throw "port-forward for svc/$Service exited early" }
    return $p
}
function Stop-PortForwards {
    foreach ($p in $script:PortForwards) {
        if ($null -ne $p -and -not $p.HasExited) { Stop-Process -Id $p.Id -Force }
    }
    $script:PortForwards.Clear()
}
function Test-EndpointReady {
    param([string]$Service)
    for ($i = 1; $i -le 30; $i++) {
        $slices = Get-KubectlJson @("-n", $Namespace, "get", "endpointslice", "-l", "kubernetes.io/service-name=$Service", "-o", "json")
        if ($null -ne $slices -and @($slices.items).Count -ge 1) {
            foreach ($slice in @($slices.items)) {
                foreach ($endpoint in @($slice.endpoints)) {
                    if (@($endpoint.addresses).Count -ge 1 -and (($endpoint.conditions.ready -eq $true) -or ($null -eq $endpoint.conditions.ready))) { return }
                }
            }
        }
        Start-Sleep -Seconds 2
    }
    throw "Service $Service has no ready endpoints"
}
function Invoke-HttpJson {
    param([string]$Url)
    return Invoke-RestMethod -Method GET -Uri $Url -TimeoutSec 20
}
function Invoke-HttpText {
    param([string]$Url)
    return Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 20
}
function Write-CommandCenterDebug {
    Write-Section "Command Center UI Failure Debug"
    kubectl -n $Namespace get deploy,svc,endpoints,pods | Select-String command-center
    kubectl -n $Namespace describe deployment command-center-api
    kubectl -n $Namespace describe deployment command-center
    kubectl -n $Namespace logs deployment/command-center-api --tail=100
    kubectl -n $Namespace logs deployment/command-center --tail=100
}

try {
    Write-Section "Deploy Cascade on kind"
    foreach ($path in @(
        "services/command-center-api/Dockerfile",
        "web/command-center/Dockerfile",
        "web/command-center/package.json",
        "infra/kubernetes/command-center-api/deployment.yaml",
        "infra/kubernetes/command-center-api/service.yaml",
        "infra/kubernetes/command-center/deployment.yaml",
        "infra/kubernetes/command-center/service.yaml"
    )) {
        if (-not (Test-Path $path)) { throw "Required Command Center UI file missing: $path" }
    }

    Invoke-Checked "Verify Docker is available" { docker info | Out-Null }
    Invoke-Checked "Verify kind is available" { kind version | Out-Null }
    Invoke-Checked "Verify kind cluster '$ClusterName' exists" { $clusters = @(kind get clusters); if ($clusters -notcontains $ClusterName) { throw "kind cluster '$ClusterName' does not exist. Create it or pass -ClusterName." } }
    Invoke-Checked "Use kind context" { kubectl config use-context "kind-$ClusterName" | Out-Null }
    Invoke-Checked "Verify Kubernetes API" { kubectl cluster-info | Out-Null }

    $deployments = @("command-center-api", "command-center")
    if (-not $SkipRemediationDeploy) {
        if ($Namespace -ne "cascade-system") { throw "Full deployment requires the cascade-system namespace used by the manifests." }

        Write-Section "Initialize Cascade Data Stores"
        foreach ($name in @($Namespace, "cascade-targets")) {
            $existingNamespace = kubectl get namespace $name --ignore-not-found -o name
            Assert-NativeSuccess "Look up namespace $name"
            if (-not $existingNamespace) {
                Invoke-Checked "Create namespace $name" { kubectl create namespace $name }
            }
        }
        $jobs = @("redpanda-topics-init", "clickhouse-schema-init", "qdrant-collection-init")
        Invoke-Checked "Recreate data-store initialization jobs" { kubectl -n $Namespace delete job @jobs --ignore-not-found=true }
        Invoke-Checked "Apply Redpanda, ClickHouse, and Qdrant manifests" {
            kubectl apply -f infra/kubernetes/redpanda -f infra/kubernetes/clickhouse -f infra/kubernetes/qdrant
        }
        foreach ($job in $jobs) {
            Invoke-Checked "Wait for $job" { kubectl -n $Namespace wait --for=condition=complete "job/$job" --timeout=360s }
        }

        $deployments = @(
            Get-ChildItem services -Directory | Where-Object { Test-Path (Join-Path $_.FullName "Dockerfile") } | ForEach-Object Name
        ) + "command-center"
    } elseif (-not $SkipNpmInstall) {
        Write-Section "Build Command Center Frontend Locally"
        Push-Location web\command-center
        try {
            Invoke-Checked "npm ci" { npm ci }
            Invoke-Checked "npm run build" { npm run build }
        } finally {
            Pop-Location
        }
    }

    Write-Section "Build Cascade Images"
    $imageNames = foreach ($name in $deployments) {
        $dockerfile = if ($name -eq "command-center") { "web/command-center/Dockerfile" } else { "services/$name/Dockerfile" }
        $imageName = "cascade-${name}:dev"
        # Keep build output off the pipeline that collects the image tags below.
        Invoke-Checked "Build $imageName" { docker build -f $dockerfile -t $imageName . | Out-Host }
        $imageName
    }
    Invoke-Checked "Load Cascade images into kind" { kind load docker-image @imageNames --name $ClusterName }

    Write-Section "Apply Cascade Manifests"
    $existing = @(kubectl -n $Namespace get deployments -o 'jsonpath={range .items[*]}{.metadata.name}{"\n"}{end}')
    Assert-NativeSuccess "List existing deployments"
    if ($SkipRemediationDeploy) {
        Invoke-Checked "Apply Command Center manifests" { kubectl apply -f infra/kubernetes/command-center-api -f infra/kubernetes/command-center }
    } else {
        Invoke-Checked "Apply platform manifests" { kubectl apply -k infra/kubernetes }
    }

    foreach ($deployment in $deployments) {
        if ($existing -contains $deployment) {
            Invoke-Checked "Restart $deployment to pick up its updated image" { kubectl -n $Namespace rollout restart "deployment/$deployment" }
        }
    }

    Write-Section "Wait For Cascade Rollouts"
    $rollouts = if ($SkipRemediationDeploy) { $deployments } else { $deployments + @("redpanda", "clickhouse", "qdrant") }
    foreach ($deployment in $rollouts) {
        Invoke-Checked "Wait for $deployment rollout" { kubectl -n $Namespace rollout status "deployment/$deployment" --timeout=360s }
    }

    Write-Section "Wait For Service Endpoints"
    foreach ($service in @("command-center-api", "command-center")) {
        Test-EndpointReady $service
        Write-Host "PASS: svc/$service has endpoints"
    }

    Write-Section "Smoke Test Command Center UI Services"
    $apiPort = Get-FreePort
    Start-PortForward "command-center-api" $apiPort 8031 | Out-Null
    $apiHealth = Invoke-HttpJson "http://localhost:$apiPort/health"
    if ($apiHealth.status -ne "ok") { throw "command-center-api /health returned unexpected payload" }
    Write-Host "PASS: command-center-api /health"
    Stop-PortForwards

    $uiPort = Get-FreePort
    Start-PortForward "command-center" $uiPort 8030 | Out-Null
    $html = Invoke-HttpText "http://localhost:$uiPort/"
    if ($html.StatusCode -ne 200 -or $html.Content -notmatch '<div id="root"') { throw "command-center / did not return expected HTML" }
    $proxyHealth = Invoke-HttpJson "http://localhost:$uiPort/api/retrieval/health"
    if (-not $proxyHealth.service) { throw "command-center /api/retrieval/health returned unexpected payload" }
    Write-Host "PASS: command-center / and /api/retrieval/health"
    Stop-PortForwards

    Write-Section "Command Center UI Deploy Complete"
    Write-Host "PASS: command-center deployed"
    Write-Host "Local access:"
    Write-Host "kubectl port-forward -n $Namespace svc/command-center 18300:8030"
    Write-Host "Open http://localhost:18300"
    Write-Host ".\scripts\accept.ps1"
} catch {
    Write-Host "ERROR: $($_.Exception.Message)"
    try { Write-CommandCenterDebug } catch { Write-Host "WARN: Failed to collect Command Center UI debug output: $($_.Exception.Message)" }
    exit 1
} finally {
    Stop-PortForwards
}
