"""Live Prefect status for the MLOps Center (real API calls only; explicit unavailability otherwise)."""

import os
import threading
import time

import httpx

API_URL = os.getenv("SOLARVISION_PREFECT_API_URL", "http://127.0.0.1:4200/api").rstrip("/")
UI_URL = os.getenv("SOLARVISION_PREFECT_UI_URL", API_URL.removesuffix("/api"))
_cache = {"at": 0.0, "value": None}
_lock = threading.Lock()


def _unavailable(reason):
    return {"status": "unavailable", "api_url": API_URL, "ui_url": UI_URL, "runs": [], "explanation": reason}


def _fetch(limit, timeout):
    with httpx.Client(timeout=timeout) as client:
        if client.get(f"{API_URL}/health").json() is not True:
            return _unavailable("Prefect API answered but reports unhealthy.")
        response = client.post(
            f"{API_URL}/flow_runs/filter",
            json={"limit": limit * 3, "sort": "START_TIME_DESC",
                  "flow_runs": {"parent_task_run_id": {"operator": "and_", "is_null_": True},
                                "state": {"type": {"any_": ["COMPLETED", "FAILED", "CRASHED", "RUNNING", "CANCELLED", "PENDING", "PAUSED", "CANCELLING"]}}}},
        )
        response.raise_for_status()
        runs = response.json()
        flow_ids = list({r["flow_id"] for r in runs})
        flows = {}
        if flow_ids:
            flows = {f["id"]: f["name"] for f in client.post(f"{API_URL}/flows/filter", json={"flows": {"id": {"any_": flow_ids}}}).json()}
    rows = []
    for run in runs[:limit]:
        state = run.get("state") or {}
        rows.append({
            "id": run["id"], "name": run["name"], "flow": flows.get(run["flow_id"], "unknown"),
            "state": state.get("name") or state.get("type"), "state_type": state.get("type"),
            "start_time": run.get("start_time"), "duration_seconds": run.get("total_run_time"),
            "url": f"{UI_URL}/runs/flow-run/{run['id']}",
        })
    return {"status": "available", "api_url": API_URL, "ui_url": UI_URL, "runs": rows,
            "explanation": "Live Prefect API; most recent top-level flow runs (scheduled-but-not-started runs excluded)."}


def prefect_status(limit=8, timeout=0.8, ttl=5.0):
    """Never raises: any connection/parse problem is reported as unavailable."""
    with _lock:
        if _cache["value"] is not None and time.monotonic() - _cache["at"] < ttl:
            return _cache["value"]
    try:
        value = _fetch(limit, timeout)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        value = _unavailable(f"Prefect API not reachable ({type(error).__name__}).")
    with _lock:
        _cache.update(at=time.monotonic(), value=value)
    return value


# ------------------------------------------------------------------------------ delivery and training (phase 8)
def delivery_status():
    """CI/CD state from the local release records (.deploy/). Nothing is invented: absent records are reported as such."""
    from src.mlops import release

    ci = release.read_ci_last(create=False)
    history = release.read_history(200, create=False)
    images = release.read_json(release.deploy_dir(False) / "images-latest.json")
    if not ci and not history and not images:
        return {"status": "unavailable", "explanation": "No local CI/CD record (.deploy/) in this runtime; the GitHub Actions result is not queried here.",
                "ci": None, "deployments": [], "image": None}
    environments = {}
    for record in history:
        if record.get("action") == "deploy":
            environments[record.get("env")] = {"env": record["env"], "namespace": record.get("namespace"), "version": record.get("version"),
                                               "status": record.get("status"), "at": record.get("at"), "note": record.get("note", ""),
                                               "rolled_back_to": ((record.get("rollback") or {}).get("restored_images") or {}).get("solarvision-api")}
    return {"status": "available", "explanation": "Local CI run, image build and Kind deployment records (.deploy/). Remote GitHub Actions runs are not queried.",
            "ci": None if not ci else {"status": ci.get("status"), "version": ci.get("version"), "finished": ci.get("finished"),
                                      "stages": [{"name": s["name"], "ok": s["ok"], "seconds": s["seconds"]} for s in ci.get("stages", [])]},
            "image": None if not images else {"version": images.get("version"), "pushed": images.get("pushed"), "built_at": images.get("built_at"),
                                              "ids": {k: v["id"][:19] for k, v in images.get("images", {}).items()}},
            "deployments": list(environments.values())}


def _registry_path():
    uri = os.getenv("SOLARVISION_MLFLOW_URI", "sqlite:///mlflow.db")
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    path = Path(uri.removeprefix("sqlite:///"))
    return path if path.is_absolute() else root / path


def ct_status(limit=8):
    """Continuous Training ledger + champion/candidates of the registry (read-only SQLite access)."""
    import sqlite3

    from src.orchestration import ct

    summary = ct.summary(limit)
    registry = []
    database = _registry_path()
    if database.is_file():
        try:
            with sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True) as db:
                for (name,) in db.execute("select name from registered_models order by name"):
                    champion = db.execute("select version from registered_model_aliases where name=? and alias='champion'", (name,)).fetchone()
                    versions = []
                    for version, status in db.execute("select version, status from model_versions where name=? order by version", (name,)):
                        tags = dict(db.execute("select key, value from model_version_tags where name=? and version=?", (name, version)).fetchall())
                        versions.append({"version": version, "status": status, "eligible": tags.get("promotion.eligible"), "run_kind": tags.get("run_kind"),
                                         "champion": bool(champion and champion[0] == version)})
                    registry.append({"model": name, "champion": champion[0] if champion else None, "versions": versions})
        except sqlite3.Error:
            registry = []
    available = summary["available"] or bool(registry)
    return {"status": "available" if available else "unavailable",
            "explanation": "Trigger ledger of the CT control plane and the MLflow registry (champion / candidate versions)." if available
            else "No CT ledger or MLflow registry in this runtime.",
            "events": summary["events"], "duplicates_ignored": summary["duplicates"], "counts": summary["counts"], "registry": registry}
