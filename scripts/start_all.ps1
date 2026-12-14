# Starts the whole SolarVision solution, in dependency order, and checks that each service REALLY answers.
#   Local (default): MLflow :5000 -> Prefect :4200 (server + worker) -> monitoring stack (Docker) + pipeline exporter :9108 -> API :8000 -> frontend :8081
#   Kubernetes     : -Mode Kubernetes checks/starts the Kind stack through scripts\k8s_final.py (staging + monitoring + pipeline), never `solarvision` (production).
# Usage (repo root):  .\scripts\start_all.ps1 [-Mode Local|Kubernetes] [-NoFrontend] [-NoPrefect] [-NoMonitoring] [-TimeoutSeconds 240]
# Nothing is deleted or reset; every started process writes its PID in .monitoring\*.pid so stop_all.ps1 stops exactly those.
param([ValidateSet("Local", "Kubernetes")][string]$Mode = "Local", [switch]$NoFrontend, [switch]$NoPrefect, [switch]$NoMonitoring, [int]$TimeoutSeconds = 420)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$state = Join-Path $root ".monitoring"
New-Item -ItemType Directory -Force $state | Out-Null
$venv = Join-Path $root ".venv\Scripts"
$unavailable = @()

function Test-Http($url, $seconds = 3) { try { (Invoke-WebRequest $url -UseBasicParsing -TimeoutSec $seconds).StatusCode -lt 400 } catch { $false } }
function Wait-Http($name, $url, $seconds) {
  $deadline = (Get-Date).AddSeconds($seconds)
  while ((Get-Date) -lt $deadline) { if (Test-Http $url) { Write-Host ("  OK   {0,-14} {1}" -f $name, $url); return $true }; Start-Sleep -Seconds 2 }
  Write-Warning ("  DOWN {0,-14} {1} (no answer after {2}s)" -f $name, $url, $seconds); $script:unavailable += $name; return $false
}
function Test-PortFree($port) { -not (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) }
function Start-Tracked($name, $file, $arguments, $workdir) {
  $pidFile = Join-Path $state "$name.pid"
  if ((Test-Path $pidFile) -and (Get-Process -Id ([int](Get-Content $pidFile)) -ErrorAction SilentlyContinue)) { Write-Host "  $name already running (pid $(Get-Content $pidFile))"; return }
  $p = Start-Process -FilePath $file -ArgumentList $arguments -WorkingDirectory $workdir -PassThru -WindowStyle Hidden `
       -RedirectStandardOutput (Join-Path $state "$name.log") -RedirectStandardError (Join-Path $state "$name.err.log")
  $p.Id | Set-Content $pidFile
  Write-Host "  started $name (pid $($p.Id))"
}

Write-Host "== Prerequisites"
if (-not (Test-Path "$venv\python.exe")) { throw "Python venv missing: create .venv first (see README)" }
if ($Mode -eq "Kubernetes" -or -not $NoMonitoring) {
  docker info --format "{{.ServerVersion}}" 2>$null | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "Docker Desktop is not running: start it, then re-run this script" }
  Write-Host "  Docker Desktop reachable"
}

if ($Mode -eq "Kubernetes") {
  & "$venv\python.exe" scripts\k8s_final.py status
  exit $LASTEXITCODE
}

$ports = @{ 5000 = "mlflow"; 4200 = "prefect"; 8000 = "api"; 8081 = "frontend"; 9090 = "prometheus"; 9093 = "alertmanager"; 3000 = "grafana"; 9095 = "alert-sink"; 9108 = "exporter" }
foreach ($port in $ports.Keys) {
  if (-not (Test-PortFree $port)) {
    $pidFile = Join-Path $state "$($ports[$port]).pid"
    $ours = (Test-Path $pidFile) -or ($ports[$port] -in "prometheus", "alertmanager", "grafana", "alert-sink", "prefect")
    if (-not $ours) { Write-Warning "  port $port ($($ports[$port])) is already used by another process: it will be reused only if it answers correctly" }
  }
}

Write-Host "== MLflow tracking server (read/write on mlflow.db, UI)"
if (-not (Test-Http "http://127.0.0.1:5000/health")) {
  $posix = (Join-Path $root "mlflow.db").Replace("\", "/")
  Start-Tracked "mlflow" "$venv\mlflow.exe" @("server", "--backend-store-uri", "sqlite:///$posix", "--host", "127.0.0.1", "--port", "5000") $root
}
Wait-Http "mlflow" "http://127.0.0.1:5000/health" 180 | Out-Null

if (-not $NoPrefect) {
  Write-Host "== Prefect server + worker (deployments stay INACTIVE unless already activated)"
  & "$PSScriptRoot\start_prefect.ps1" *> (Join-Path $state "start_prefect.log")
  Wait-Http "prefect" "http://127.0.0.1:4200/api/health" 90 | Out-Null
}

if (-not $NoMonitoring) {
  Write-Host "== Monitoring: exporter + Prometheus + Alertmanager + Grafana + alert sink"
  $env:SOLARVISION_PROMETHEUS_URL = "http://127.0.0.1:9090"
  & "$PSScriptRoot\start_monitoring.ps1" -NoWait *> (Join-Path $state "start_monitoring.log")
}

Write-Host "== API (3 served models: panel, defect, ResNet18)"
if (-not (Test-Http "http://127.0.0.1:8000/health")) {
  if ($env:SOLARVISION_MODEL_SOURCE -eq "registry") { Write-Host "  serving the MLflow champion (SOLARVISION_MODEL_SOURCE=registry)" }
  Start-Tracked "api" "$venv\python.exe" @("-m", "uvicorn", "src.api.main:app", "--host", "127.0.0.1", "--port", "8000") $root
}
Wait-Http "api" "http://127.0.0.1:8000/ready" $TimeoutSeconds | Out-Null

if (-not $NoFrontend) {
  Write-Host "== Frontend (React, dev server)"
  if (-not (Get-Command bun -ErrorAction SilentlyContinue)) { Write-Warning "  bun not found: frontend skipped"; $unavailable += "frontend" }
  else {
    if (-not (Test-Http "http://127.0.0.1:8081/")) { Start-Tracked "frontend" "cmd.exe" @("/c", "bun", "run", "dev", "--host", "127.0.0.1", "--port", "8081") (Join-Path $root "frontend") }
    Wait-Http "frontend" "http://127.0.0.1:8081/" 240 | Out-Null
  }
}

if (-not $NoMonitoring) {
  Write-Host "== Waiting for monitoring health"
  foreach ($item in @(@("prometheus", "http://127.0.0.1:9090/-/healthy"), @("alertmanager", "http://127.0.0.1:9093/-/healthy"), @("grafana", "http://127.0.0.1:3000/api/health"), @("alert-sink", "http://127.0.0.1:9095/health"), @("exporter", "http://127.0.0.1:9108/metrics"))) {
    Wait-Http $item[0] $item[1] 120 | Out-Null
  }
}

Write-Host ""
Write-Host "== URLs"
Write-Host "  Frontend      http://127.0.0.1:8081   (Settings: API URL http://127.0.0.1:8000)"
Write-Host "  API / docs    http://127.0.0.1:8000   /docs  /ready  /metrics  /version"
Write-Host "  MLflow        http://127.0.0.1:5000"
Write-Host "  Prefect       http://127.0.0.1:4200"
Write-Host "  Prometheus    http://127.0.0.1:9090"
Write-Host "  Alertmanager  http://127.0.0.1:9093"
Write-Host "  Grafana       http://127.0.0.1:3000   (admin, password in .monitoring\grafana-admin-password)"
Write-Host "  Alert sink    http://127.0.0.1:9095/alerts"
if ($unavailable.Count) { Write-Warning "UNAVAILABLE: $($unavailable -join ', ')"; exit 1 }
Write-Host "All requested services answer."
