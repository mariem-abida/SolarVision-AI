# Starts the local Prefect stack: server (API + UI, persistent SQLite in .prefect/), work pool, process worker,
# and the SolarVision deployments.  UI: http://127.0.0.1:4200   API: http://127.0.0.1:4200/api
# Usage (repo root):  .\scripts\start_prefect.ps1 [-Port 4200] [-NoWorker] [-NoDeploy]
param([int]$Port = 4200, [switch]$NoWorker, [switch]$NoDeploy)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root ".venv\Scripts"
$home_ = Join-Path $root ".prefect"
$pids = Join-Path $home_ "pids"
New-Item -ItemType Directory -Force $pids | Out-Null
$env:PREFECT_HOME = $home_
$env:PREFECT_API_URL = "http://127.0.0.1:$Port/api"
$env:PREFECT_SERVER_ANALYTICS_ENABLED = "false"
$env:PREFECT_SERVER_API_HOST = "127.0.0.1"
$env:PYTHONPATH = $root
$env:PYTHONIOENCODING = "utf-8"
Set-Location $root

function Test-Api { try { (Invoke-WebRequest "http://127.0.0.1:$Port/api/health" -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200 } catch { $false } }

if (Test-Api) { Write-Host "Prefect server already healthy on port $Port" }
else {
  if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) { throw "Port $Port is busy and is not a healthy Prefect server" }
  $server = Start-Process -FilePath "$venv\prefect.exe" -ArgumentList "server","start","--host","127.0.0.1","--port","$Port" -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $home_ "server.out.log") -RedirectStandardError (Join-Path $home_ "server.err.log")
  $server.Id | Out-File (Join-Path $pids "server.pid") -Encoding ascii
  for ($i = 0; $i -lt 60 -and -not (Test-Api); $i++) { Start-Sleep -Seconds 2 }
  if (-not (Test-Api)) { throw "Prefect server did not become healthy; see .prefect\server.err.log" }
  Write-Host "Prefect server started (pid $($server.Id))"
}

if (-not $NoDeploy) { & "$venv\python.exe" -m src.orchestration.deployments }
if (-not $NoWorker) {
  $workerPid = Join-Path $pids "worker.pid"
  $alive = (Test-Path $workerPid) -and (Get-Process -Id ([int](Get-Content $workerPid)) -ErrorAction SilentlyContinue)
  if (-not $alive) {
    $worker = Start-Process -FilePath "$venv\prefect.exe" -ArgumentList "worker","start","--pool","solarvision-local","--type","process" -PassThru -WindowStyle Hidden `
      -RedirectStandardOutput (Join-Path $home_ "worker.out.log") -RedirectStandardError (Join-Path $home_ "worker.err.log")
    $worker.Id | Out-File $workerPid -Encoding ascii
    Write-Host "Worker started (pid $($worker.Id))"
  } else { Write-Host "Worker already running" }
}
Write-Host "UI: http://127.0.0.1:$Port"
