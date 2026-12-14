# Stops the local Prefect worker and server (history stays in .prefect\prefect.db).
$root = Split-Path -Parent $PSScriptRoot
$pids = Join-Path $root ".prefect\pids"
foreach ($name in "worker", "server") {
  $file = Join-Path $pids "$name.pid"
  if (Test-Path $file) {
    $id = [int](Get-Content $file)
    if (Get-Process -Id $id -ErrorAction SilentlyContinue) { taskkill /PID $id /T /F | Out-Null; Write-Host "stopped $name (pid $id)" }
    Remove-Item $file -Force
  }
}
