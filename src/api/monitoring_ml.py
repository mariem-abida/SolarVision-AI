"""GET /monitoring/ml - what the System Monitoring page needs about the phase 9 stack. Read-only, no client parameters.

Service URLs come from the server environment (never from the request). Each probe is a short real HTTP call; a service that
does not answer is reported unavailable instead of being assumed. Supervised quality is shown only when it was really measured.
"""

import json
import os
import threading
import time
from contextlib import closing

import httpx
from fastapi import APIRouter

from src.monitoring import config, drift, metrics, runtime, store

router = APIRouter()
_cache = {"at": 0.0, "value": None}
_lock = threading.Lock()
SERVICES = {
    "prometheus": ("SOLARVISION_PROMETHEUS_URL", "http://127.0.0.1:9090", "/-/healthy"),
    "alertmanager": ("SOLARVISION_ALERTMANAGER_URL", "http://127.0.0.1:9093", "/-/healthy"),
    "grafana": ("SOLARVISION_GRAFANA_URL", "http://127.0.0.1:3000", "/api/health"),
}
DASHBOARDS = (("sv-system", "System & API Monitoring"), ("sv-model", "Model Monitoring"), ("sv-pipeline", "MLOps Pipeline Monitoring"))


def _probe(name):
    variable, default, path = SERVICES[name]
    base = os.getenv(variable, default).rstrip("/")
    try:
        ok = httpx.get(base + path, timeout=0.8).status_code == 200
        return {"status": "available" if ok else "unavailable", "url": base}
    except httpx.HTTPError:
        return {"status": "unavailable", "url": base}


def _alerts(alertmanager):
    if alertmanager["status"] != "available":
        return {"status": "unavailable", "active": [], "explanation": "Alertmanager is not reachable: no alert state can be shown."}
    try:
        found = httpx.get(alertmanager["url"] + "/api/v2/alerts", params={"active": "true", "silenced": "false", "inhibited": "false"}, timeout=1.5).json()
    except (httpx.HTTPError, ValueError):
        return {"status": "unavailable", "active": [], "explanation": "Alertmanager did not answer the alert query."}
    return {"status": "available", "explanation": "Active alerts from Alertmanager (scope=test alerts are validation signals).", "active": [
        {"name": a["labels"].get("alertname"), "severity": a["labels"].get("severity"), "scope": a["labels"].get("scope", "real"), "since": a.get("startsAt"),
         "summary": (a.get("annotations") or {}).get("summary")} for a in found]}


def _inference():
    tally = {}
    for family in metrics.INFERENCES.collect():
        for sample in family.samples:
            if sample.name.endswith("_total"):
                entry = tally.setdefault(sample.labels["model"], {"ok": 0, "error": 0})
                entry[sample.labels["status"]] = int(sample.value)
    return {"status": "available", "since": "API process start", "models": tally}


def _drift_and_quality(origin):
    cfg = config.load()
    drift_state, quality_state = {}, {}
    for domain in config.DOMAINS:
        reference = drift.load_reference(domain)
        drift_state[domain] = {"reference_version": reference["version"] if reference else None, **{
            kind: ({"state": "reference_missing"} if reference is None else drift.status(domain, kind, cfg, None, origin)) for kind in ("data", "prediction")}}
        with closing(store.connect()) as conn:
            row = conn.execute("select * from quality_snapshots where model=? and origin=? order by id desc limit 1", (domain, origin)).fetchone()
        quality_state[config.MODEL_OF[domain]] = ({"state": "unavailable_no_ground_truth", "n_labeled": 0, "metrics": None,
                                                    "explanation": "No evaluation has run yet; supervised metrics need real ground truth."} if row is None else
                                                   {"state": row["state"], "n_labeled": row["n_labeled"], "metrics": json.loads(row["metrics"]) if row["metrics"] else None,
                                                    "baseline": json.loads(row["baseline"]) if row["baseline"] else None, "evaluated_at": row["evaluated_at"]})
    return drift_state, quality_state


def build():
    services = {name: _probe(name) for name in SERVICES}
    grafana = services["grafana"]["url"]
    try:
        drift_state, quality_state = _drift_and_quality(runtime.origin())
        counts = store.counts()
    except Exception:  # noqa: BLE001 - never break the page
        drift_state, quality_state, counts = {}, {}, {}
    from src.orchestration import ct

    summary = ct.summary(5, scope="real")
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "origin": runtime.origin(), "services": services, "alerts": _alerts(services["alertmanager"]),
        "inference": _inference(), "predictions_logged": counts, "drift": drift_state, "quality": quality_state,
        "dashboards": [{"title": title, "url": f"{grafana}/d/{uid}"} for uid, title in DASHBOARDS],
        "continuous_training": {"real_events": summary["events"], "counts": summary["counts"], "explanation": "Real events only; validation (scope=test) events are counted but not listed."},
    }


@router.get("/monitoring/ml")
def monitoring_ml():
    with _lock:
        if _cache["value"] is not None and time.monotonic() - _cache["at"] < 5:
            return _cache["value"]
    value = build()
    with _lock:
        _cache.update(at=time.monotonic(), value=value)
    return value
