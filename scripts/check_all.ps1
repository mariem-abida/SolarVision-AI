# Read-only health check of the whole solution (no start, no stop, no write). Exit code 0 only if every checked service answers.
# Usage: .\scripts\check_all.ps1 [-Mode Local|Kubernetes]
param([ValidateSet("Local", "Kubernetes")][string]$Mode = "Local")
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$venv = Join-Path $root ".venv\Scripts"
if ($Mode -eq "Kubernetes") { & "$venv\python.exe" scripts\k8s_final.py check; exit $LASTEXITCODE }
$failed = 0
function Check($name, $url, $test) {
  try {
    $r = Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 5
    $ok = if ($test) { & $test $r.Content } else { $r.StatusCode -lt 400 }
  } catch { $ok = $false }
  if ($ok) { Write-Host ("OK    {0,-14} {1}" -f $name, $url) } else { Write-Host ("DOWN  {0,-14} {1}" -f $name, $url); $script:failed++ }
}
Check "api-ready" "http://127.0.0.1:8000/ready" $null
Check "api-metrics" "http://127.0.0.1:8000/metrics" { param($c) $c -match "solarvision_api_ready 1" }
Check "frontend" "http://127.0.0.1:8081/" $null
Check "mlflow" "http://127.0.0.1:5000/health" $null
Check "prefect" "http://127.0.0.1:4200/api/health" $null
Check "prometheus" "http://127.0.0.1:9090/-/healthy" $null
Check "alertmanager" "http://127.0.0.1:9093/-/healthy" $null
Check "grafana" "http://127.0.0.1:3000/api/health" $null
Check "alert-sink" "http://127.0.0.1:9095/health" $null
Check "exporter" "http://127.0.0.1:9108/metrics" { param($c) $c -match 'solarvision_exporter_source_up\{source="prefect"\} 1' }
try {
  $t = (Invoke-WebRequest "http://127.0.0.1:9090/api/v1/targets" -UseBasicParsing -TimeoutSec 5).Content | ConvertFrom-Json
  $down = @($t.data.activeTargets | Where-Object { $_.health -ne "up" })
  if ($down.Count) { Write-Host "DOWN  prometheus targets: $(($down | ForEach-Object { $_.labels.job }) -join ', ')"; $failed++ } else { Write-Host "OK    prometheus targets: all $($t.data.activeTargets.Count) up" }
} catch { Write-Host "DOWN  prometheus targets unreadable"; $failed++ }
& "$venv\python.exe" -c "import sys;sys.path.insert(0,'.');from src.mlops import candidate;print('OK    checkpoints md5', candidate.historical_fingerprints())"
if ($failed) { Write-Host "$failed check(s) failed"; exit 1 }
Write-Host "All checks passed"
