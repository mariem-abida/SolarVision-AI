"""Prometheus exporter for the MLOps pipeline (Prefect, CT ledger, MLflow registry, local CD records).

Runs on the host next to the Prefect stack (default 127.0.0.1:9108) because those sources are host-local. Every value is read
from the real source at scrape time (cached a few seconds); a source that cannot be read yields ``solarvision_exporter_source_up 0``
and NO series - nothing is estimated. CT events carry their ``scope`` (real|test) so validation activity never looks like production.

  python -m src.monitoring.exporter [--host 127.0.0.1] [--port 9108]
"""

import argparse
import collections
import json
import sqlite3
import sys
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily
from prometheus_client.exposition import CONTENT_TYPE_LATEST

from src.mlops import release
from src.orchestration import ct, status

CACHE_SECONDS = 5.0
WINDOW_HOURS = 24


class PipelineCollector:
    def __init__(self):
        self._lock = threading.Lock()
        self._at, self._families = 0.0, []
        self._flow_names = {}

    # ------------------------------------------------------------------------------------------ sources
    def _prefect(self):
        api = status.API_URL
        with httpx.Client(timeout=3) as client:
            if client.get(f"{api}/health").json() is not True:
                raise RuntimeError("prefect unhealthy")
            since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - WINDOW_HOURS * 3600))
            runs = client.post(f"{api}/flow_runs/filter", json={"limit": 200, "sort": "START_TIME_DESC", "flow_runs": {
                "parent_task_run_id": {"operator": "and_", "is_null_": True}, "start_time": {"after_": since}}}).json()
            missing = [r["flow_id"] for r in runs if r["flow_id"] not in self._flow_names]
            if missing:
                for flow in client.post(f"{api}/flows/filter", json={"flows": {"id": {"any_": list(set(missing))}}}).json():
                    self._flow_names[flow["id"]] = flow["name"]
        counts, duration, last = collections.Counter(), {}, {}
        for run in runs:
            name = self._flow_names.get(run["flow_id"], "unknown")
            state = (run.get("state") or {}).get("type", "UNKNOWN").lower()
            counts[(name, state)] += 1
            if state in ("completed", "failed", "crashed") and name not in duration:
                duration[name], last[name] = run.get("total_run_time") or 0.0, (run.get("end_time") or run.get("start_time") or "")
        runs_family = GaugeMetricFamily("solarvision_prefect_flow_runs", f"Top-level Prefect flow runs started in the last {WINDOW_HOURS} h (all scopes: Prefect does not distinguish test runs)", labels=["flow", "state"])
        for (name, state), n in sorted(counts.items()):
            runs_family.add_metric([name, state], n)
        duration_family = GaugeMetricFamily("solarvision_prefect_last_flow_duration_seconds", "Run time of the most recent finished run of each flow", labels=["flow"])
        for name, value in duration.items():
            duration_family.add_metric([name], value)
        return [runs_family, duration_family]

    def _ledger(self):
        summary = ct.summary(1)
        if not summary["available"]:
            raise RuntimeError("no ledger")
        events = CounterMetricFamily("solarvision_ct_events", "Continuous Training events by scope, trigger, status and outcome", labels=["scope", "trigger", "status", "outcome"])
        last = GaugeMetricFamily("solarvision_ct_last_event_timestamp_seconds", "Unix time of the most recent CT event per scope", labels=["scope"])
        with closing(ct.connect()) as conn:
            for row in conn.execute("select scope, trigger, status, coalesce(outcome,'none') outcome, count(*) n from events group by 1,2,3,4"):
                events.add_metric([row["scope"], row["trigger"], row["status"], row["outcome"]], row["n"])
            for row in conn.execute("select scope, max(received_at) t from events group by scope"):
                last.add_metric([row["scope"]], row["t"])
            duplicates = conn.execute("select count(*) from event_log where status='duplicate_delivery'").fetchone()[0]
        dup = CounterMetricFamily("solarvision_ct_duplicate_deliveries", "Duplicate CT event deliveries ignored (no second training)")
        dup.add_metric([], duplicates)
        return [events, last, dup]

    def _registry(self):
        database = status._registry_path()
        if not database.is_file():
            raise RuntimeError("no registry")
        champion = GaugeMetricFamily("solarvision_registry_champion_version", "Version holding the champion alias of each registered model", labels=["model"])
        versions = GaugeMetricFamily("solarvision_registry_versions", "Registered versions per model by promotion eligibility tag", labels=["model", "eligibility"])
        with sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True) as db:
            for (name,) in db.execute("select name from registered_models"):
                alias = db.execute("select version from registered_model_aliases where name=? and alias='champion'", (name,)).fetchone()
                if alias:
                    champion.add_metric([name], float(alias[0]))
                tally = collections.Counter()
                for (version,) in db.execute("select version from model_versions where name=?", (name,)):
                    tag = db.execute("select value from model_version_tags where name=? and version=? and key='promotion.eligible'", (name, version)).fetchone()
                    tally[{"true": "eligible", "false": "ineligible"}.get(tag[0] if tag else None, "unknown")] += 1
                for eligibility, n in tally.items():
                    versions.add_metric([name, eligibility], n)
        return [champion, versions]

    def _deploy(self):
        history = release.read_history(1000, create=False)
        tally = collections.Counter((r.get("action", "?"), r.get("env", "?"), r.get("status", "?")) for r in history)
        family = CounterMetricFamily("solarvision_deploy_events", "Local CD actions recorded in .deploy/history.jsonl", labels=["action", "env", "status"])
        for key, n in tally.items():
            family.add_metric(list(key), n)
        return [family]

    # ------------------------------------------------------------------------------------------ collect
    def collect(self):
        with self._lock:
            if time.monotonic() - self._at > CACHE_SECONDS:
                families, up = [], GaugeMetricFamily("solarvision_exporter_source_up", "1 when the pipeline source could be read at the last scrape", labels=["source"])
                for source, reader in (("prefect", self._prefect), ("ct_ledger", self._ledger), ("registry", self._registry), ("deploy_history", self._deploy)):
                    try:
                        families += reader()
                        up.add_metric([source], 1)
                    except Exception:  # noqa: BLE001 - unreadable source => explicit 0, no series
                        up.add_metric([source], 0)
                self._families, self._at = [up, *families], time.monotonic()
            return list(self._families)


def make_registry():
    registry = CollectorRegistry()
    registry.register(PipelineCollector())
    return registry


def serve(host, port):
    registry = make_registry()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path.split("?")[0] == "/metrics":
                body, code = generate_latest(registry), 200
            elif self.path == "/health":
                body, code = b"ok", 200
            else:
                body, code = b"not found", 404
            self.send_response(code)
            self.send_header("Content-Type", CONTENT_TYPE_LATEST if code == 200 and self.path != "/health" else "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            return

    server = ThreadingHTTPServer((host, port), Handler)
    print(json.dumps({"event": "exporter_listening", "host": host, "port": port}), flush=True)
    server.serve_forever()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9108)
    args = parser.parse_args(argv)
    serve(args.host, args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
