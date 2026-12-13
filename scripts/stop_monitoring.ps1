# Stops the monitoring stack. Data volumes (Prometheus TSDB, Grafana, alert history) are KEPT; pass -Purge to delete them.
param([switch]$Purge)
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$state = Join-Path $root ".monitoring"
foreach ($name in "exporter", "api") {
  $file = Join-Path $state "$name.pid"
  if (Test-Path $file) {
    $id = [int](Get-Content $file)
    if (Get-Process -Id $id -ErrorAction SilentlyContinue) { taskkill /PID $id /T /F | Out-Null; Write-Host "stopped $name (pid $id)" }
    Remove-Item $file -Force
  }
}
$env:GRAFANA_ADMIN_PASSWORD = [guid]::NewGuid().ToString("N")  # compose needs a value to parse; nothing is started on stop
$ErrorActionPreference = "Continue"
if ($Purge) { docker compose -f compose.monitoring.yaml down -v } else { docker compose -f compose.monitoring.yaml down }
