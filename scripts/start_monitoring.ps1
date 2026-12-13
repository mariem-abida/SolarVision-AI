# Starts the SolarVision monitoring stack: pipeline exporter (host, 127.0.0.1:9108) + Prometheus/Alertmanager/Grafana/alert sink (Docker).
# The API is started separately (python -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000) or with -WithApi.
# Usage: .\scripts\start_monitoring.ps1 [-WithApi] [-NoExporter] [-NoWait]
param([switch]$WithApi, [switch]$NoExporter, [switch]$NoWait)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$state = Join-Path $root ".monitoring"
New-Item -ItemType Directory -Force $state | Out-Null
$venv = Join-Path $root ".venv\Scripts"

# Grafana admin password: generated once, kept in the git-ignored .monitoring folder, never printed.
$passwordFile = Join-Path $state "grafana-admin-password"
if (-not (Test-Path $passwordFile)) {
  $bytes = New-Object byte[] 18; [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  [Convert]::ToBase64String($bytes).Replace("+", "A").Replace("/", "B").Replace("=", "") | Set-Content -NoNewline $passwordFile
}
$env:GRAFANA_ADMIN_PASSWORD = (Get-Content $passwordFile -Raw).Trim()
$env:PREFECT_API_URL = "http://127.0.0.1:4200/api"

function Start-HostProcess($name, $arguments) {
  $pidFile = Join-Path $state "$name.pid"
  if ((Test-Path $pidFile) -and (Get-Process -Id ([int](Get-Content $pidFile)) -ErrorAction SilentlyContinue)) { Write-Host "$name already running"; return }
  $p = Start-Process -FilePath (Join-Path $venv "python.exe") -ArgumentList $arguments -WorkingDirectory $root -PassThru -WindowStyle Hidden `
       -RedirectStandardOutput (Join-Path $state "$name.log") -RedirectStandardError (Join-Path $state "$name.err.log")
  $p.Id | Set-Content $pidFile
  Write-Host "started $name (pid $($p.Id))"
}

if (-not $NoExporter) { Start-HostProcess "exporter" @("-m", "src.monitoring.exporter", "--host", "127.0.0.1", "--port", "9108") }
if ($WithApi) { Start-HostProcess "api" @("-m", "uvicorn", "src.api.main:app", "--host", "127.0.0.1", "--port", "8000") }

# Docker prints progress on stderr: judge only by the exit code.
$ErrorActionPreference = "Continue"
docker compose -f compose.monitoring.yaml up -d
if ($LASTEXITCODE -ne 0) { throw "docker compose failed ($LASTEXITCODE)" }
if (-not $NoWait) {
  $deadline = (Get-Date).AddMinutes(3)
  do {
    Start-Sleep -Seconds 3
    $states = docker compose -f compose.monitoring.yaml ps --format "{{.Service}}={{.Health}}"
    $pending = $states | Where-Object { $_ -notmatch "=healthy$" }
  } while ($pending -and (Get-Date) -lt $deadline)
  if ($pending) { Write-Warning "not healthy yet: $($pending -join ', ')" }
}
Write-Host "Prometheus   http://127.0.0.1:9090"
Write-Host "Alertmanager http://127.0.0.1:9093"
Write-Host "Grafana      http://127.0.0.1:3000  (user admin, password in .monitoring\grafana-admin-password)"
Write-Host "Alert sink   http://127.0.0.1:9095/alerts"
