# Starts the MLflow Tracking Server + UI on the project's SQLite store (http://127.0.0.1:5000).
# Usage (from repo root):  .\scripts\start_mlflow_server.ps1 [-Port 5000]
param([int]$Port = 5000)
$root = Split-Path -Parent $PSScriptRoot
$posix = $root.Replace([string][char]92, "/")
$env:MLFLOW_DISABLE_AGENT_HINT = "1"
& "$root\.venv\Scripts\mlflow.exe" server --backend-store-uri "sqlite:///$posix/mlflow.db" --host 127.0.0.1 --port $Port
