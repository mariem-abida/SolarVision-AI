# Stops everything start_all.ps1 started. Volumes, databases (mlflow.db, SQLite histories, Prefect DB, Prometheus/Grafana volumes),
# checkpoints and the CT ledger are KEPT. Kind namespaces are left running unless -KindDown is given (then only solarvision-monitoring
# and solarvision-staging pods are scaled to 0, nothing is deleted; `solarvision` production is never touched).
# Usage: .\scripts\stop_all.ps1 [-KindDown]
param([switch]$KindDown)
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$state = Join-Path $root ".monitoring"
foreach ($name in "frontend", "api", "mlflow") {
  $file = Join-Path $state "$name.pid"
  if (Test-Path $file) {
    $id = [int](Get-Content $file)
    if (Get-Process -Id $id -ErrorAction SilentlyContinue) { taskkill /PID $id /T /F | Out-Null; Write-Host "stopped $name (pid $id)" } else { Write-Host "$name not running" }
    Remove-Item $file -Force
  }
}
# The MLflow launcher can exit while its server workers keep the port: when :5000 still answers as MLflow, stop that listener
# (and its worker children). Nothing else is touched.
$listener = Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($listener) {
  $isMlflow = $false
  try { $isMlflow = ((Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 "http://127.0.0.1:5000/version").Content -match '^\d+\.\d+') } catch { }
  if ($isMlflow) {
    $owner = $listener.OwningProcess
    foreach ($child in (Get-CimInstance Win32_Process -Filter "ParentProcessId=$owner" -ErrorAction SilentlyContinue)) { taskkill /PID $child.ProcessId /T /F | Out-Null }
    taskkill /PID $owner /T /F 2>&1 | Out-Null
    Write-Host "stopped orphaned MLflow server (port 5000)"
  }
}
& "$PSScriptRoot\stop_monitoring.ps1" 2>&1 | Out-Null
Write-Host "monitoring stack stopped (volumes kept)"
& "$PSScriptRoot\stop_prefect.ps1" 2>&1 | Out-Null
Write-Host "Prefect stopped (history kept in .prefect)"
if ($KindDown) {
  foreach ($ns in "solarvision-staging", "solarvision-monitoring") {
    kubectl --context kind-solarvision -n $ns scale deployment --all --replicas=0 2>&1 | Out-Null
    Write-Host "scaled $ns to 0 (PVCs kept)"
  }
}
Write-Host "Data preserved. Restart with .\scripts\start_all.ps1"
