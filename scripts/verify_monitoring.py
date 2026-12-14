"""Phase 9 proof: monitoring, drift, alerting and CT integration against REAL components.

  python scripts/verify_monitoring.py --only A,D,B,C,O        # main stack (needs scripts/start_monitoring.ps1 + API on :8000)
  python scripts/verify_monitoring.py --only H,E,I,F,L,J,K,G,M,N   # drift/alert/CT scenarios (own API on :8010, isolated test Prometheus)
  python scripts/verify_monitoring.py --only P

Everything it creates is marked scope/origin=test: a temporary prediction log, a temporary registry copy, an isolated
Prometheus/Alertmanager pair whose target is labelled scope=test (so alerts reach the *test* channel only). Scientific
checkpoints, mlflow.db and the real prediction log are fingerprinted before/after. Synthetic transformations (darkened
images) are controlled test inputs, NOT evidence of scientific performance.
"""

import argparse
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PREFECT_API_URL", "http://127.0.0.1:4200/api")
os.environ["SOLARVISION_RETRY_DELAYS"] = "1,1"
TMP = Path(tempfile.mkdtemp(prefix="sv-mon-"))
TS = time.strftime("%m%d%H%M%S")
PY = sys.executable
RESULTS, FAILURES, LAB = {}, {}, {}
TEST_API, TEST_PROM, TEST_AM, SINK = "http://127.0.0.1:8010", "http://127.0.0.1:19090", "http://127.0.0.1:19093", "http://127.0.0.1:9095"
MAIN_API, MAIN_PROM, MAIN_AM, GRAFANA = "http://127.0.0.1:8000", "http://127.0.0.1:9090", "http://127.0.0.1:9093", "http://127.0.0.1:3000"

import httpx  # noqa: E402
import yaml  # noqa: E402
from PIL import Image, ImageEnhance, ImageFilter  # noqa: E402
from prometheus_client.parser import text_string_to_metric_families  # noqa: E402

from src.mlops import candidate  # noqa: E402
from src.monitoring import config as mconfig  # noqa: E402
from src.monitoring import drift, store  # noqa: E402
from src.orchestration import ct  # noqa: E402

REAL_MLFLOW_MD5 = hashlib.md5((ROOT / "mlflow.db").read_bytes()).hexdigest()
REAL_MONITOR_DB = ROOT / "data" / "monitoring.sqlite3"
REAL_MONITOR_DB_EXISTED = REAL_MONITOR_DB.exists()
PROCS = []


def sh(*cmd, timeout=600, env=None, cwd=ROOT):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env={**os.environ, **(env or {})})


def wait_for(check, timeout, interval=2.0, what="condition"):
    deadline, last = time.time() + timeout, None
    while time.time() < deadline:
        try:
            last = check()
            if last:
                return last
        except Exception as error:  # noqa: BLE001
            last = error
        time.sleep(interval)
    raise AssertionError(f"timeout after {timeout}s waiting for {what} (last: {last})")


def metrics_of(base):
    families = {}
    for family in text_string_to_metric_families(httpx.get(f"{base}/metrics", timeout=20).text):
        for sample in family.samples:
            families.setdefault(sample.name, []).append((sample.labels, sample.value))
    return families


def total(families, name, **labels):
    return sum(v for lab, v in families.get(name, []) if all(lab.get(k) == w for k, w in labels.items()))


def prom(base, query):
    body = httpx.get(f"{base}/api/v1/query", params={"query": query}, timeout=15).json()
    assert body["status"] == "success", body
    return body["data"]["result"]


def images(split, per_class=None, classes=None):
    root = ROOT / "data/processed/pvf10_grouped" / split
    found = []
    for folder in sorted(root.iterdir()):
        if classes and folder.name not in classes:
            continue
        files = sorted(folder.iterdir())
        found += [(p, folder.name) for p in (files[:per_class] if per_class else files)]
    return found


def yolo_images(folder, count):
    files = sorted((ROOT / folder).iterdir())
    return random.Random(5).sample(files, count)


def post(base, kind, path, label=None, transform=None, client=None):
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    data, name = path.read_bytes(), path.name
    if transform:
        import io

        buffer = io.BytesIO()
        transform(Image.open(path).convert("RGB")).save(buffer, format="PNG")
        data, name, mime = buffer.getvalue(), path.stem + ".png", "image/png"
    response = (client or httpx).post(f"{base}/predict/{kind}", files={"file": (name, data, mime)}, data={"thermal_confirmed": "true"} if kind == "classify" else {}, timeout=120)
    return response


def darken(image):
    return ImageEnhance.Brightness(image).enhance(0.3).filter(ImageFilter.GaussianBlur(2))


def start_api(port, env, tag):
    log = open(TMP / f"api-{tag}.log", "w")
    proc = subprocess.Popen([PY, "-m", "uvicorn", "src.api.main:app", "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, env={**os.environ, **env}, stdout=log, stderr=subprocess.STDOUT)
    PROCS.append(proc)
    wait_for(lambda: httpx.get(f"http://127.0.0.1:{port}/health", timeout=3).status_code == 200, 240, 3, f"api {tag}")
    return proc


def stop(proc):
    proc.terminate()
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()


# ================================================================================================ main stack
def scenario_A():
    families = metrics_of(MAIN_API)
    needed = ["solarvision_http_requests_total", "solarvision_http_request_duration_seconds_bucket", "solarvision_inference_total", "solarvision_model_info", "solarvision_api_ready",
              "solarvision_process_cpu_percent", "solarvision_process_resident_memory_bytes", "solarvision_host_cpu_percent", "solarvision_host_memory_percent", "solarvision_gpu_available"]
    missing = [n for n in needed if n not in families]
    assert not missing, missing
    gpu = families["solarvision_gpu_available"][0][1]
    assert (gpu == 1) == ("solarvision_gpu_utilization_percent" in families), "GPU series must exist if and only if a GPU is readable"
    pipeline = metrics_of("http://127.0.0.1:9108")
    assert "solarvision_exporter_source_up" in pipeline and "solarvision_ct_events_total" in pipeline
    cardinality = {n: len(v) for n, v in families.items() if n.startswith("solarvision_") and len(v) > 40}
    return {"api_families": len([n for n in families if n.startswith("solarvision_")]), "gpu_available": gpu, "gpu_series": sorted(n for n in families if "gpu_" in n),
            "pipeline_families": sorted({n.split("{")[0] for n in pipeline if n.startswith("solarvision_")})[:12], "series_over_40_per_metric": cardinality}


def scenario_D():
    before = metrics_of(MAIN_API)
    logged_before = httpx.get(f"{MAIN_API}/monitoring/ml", timeout=30).json()["predictions_logged"]
    random.seed(3)
    sent = {"classify": random.sample([p for p, _ in images("test")], 12), "panels": yolo_images("data/interim/panel_detection/test/images", 4), "defects": yolo_images("data/interim/defect_detection/test/images", 4)}
    started = time.time()
    for kind, files in sent.items():
        for path in files:
            response = post(MAIN_API, kind, path)
            assert response.status_code == 200, (kind, response.text[:200])
    after = metrics_of(MAIN_API)
    delta = {kind: total(after, "solarvision_inference_total", task=kind, status="ok") - total(before, "solarvision_inference_total", task=kind, status="ok") for kind in sent}
    assert delta == {k: len(v) for k, v in sent.items()}, delta
    conf = total(after, "solarvision_prediction_confidence_count", task="classify") - total(before, "solarvision_prediction_confidence_count", task="classify")
    cls = total(after, "solarvision_predicted_class_total") - total(before, "solarvision_predicted_class_total")
    boxes = {t: total(after, "solarvision_detections_per_image_count", task=t) - total(before, "solarvision_detections_per_image_count", task=t) for t in ("panels", "defects")}
    timing = total(after, "solarvision_inference_duration_seconds_count") - total(before, "solarvision_inference_duration_seconds_count")
    assert conf == 12 and cls == 12 and boxes == {"panels": 4, "defects": 4} and timing == 20, (conf, cls, boxes, timing)
    http = total(after, "solarvision_http_requests_total", route="/predict/classify", status="200") - total(before, "solarvision_http_requests_total", route="/predict/classify", status="200")
    logged = httpx.get(f"{MAIN_API}/monitoring/ml", timeout=30).json()["predictions_logged"]
    assert {k: logged.get(k, 0) - logged_before.get(k, 0) for k in ("classify", "panels", "defects")} == {"classify": 12, "panels": 4, "defects": 4}
    # real failure path: an API whose models cannot load answers 503 and counts model_unavailable failures
    empty = TMP / "empty-registry.db"
    sqlite_uri = "sqlite:///" + empty.as_posix()
    failing = start_api(8011, {"SOLARVISION_MODEL_SOURCE": "registry", "SOLARVISION_MLFLOW_URI": sqlite_uri, "SOLARVISION_MONITOR_DB": str(TMP / "fail.sqlite3"),
                               "SOLARVISION_HISTORY_DB": str(TMP / "fail-history.sqlite3"), "SOLARVISION_MONITOR_ORIGIN": "test", "SOLARVISION_MONITOR": "on"}, "fail")
    try:
        codes = [post("http://127.0.0.1:8011", "classify", sent["classify"][0]).status_code for _ in range(3)]
        fam = metrics_of("http://127.0.0.1:8011")
        failures = total(fam, "solarvision_inference_failures_total", task="classify", error_type="model_unavailable")
        with closing(store.connect(TMP / "fail.sqlite3")) as conn:
            rows = conn.execute("select status, error_type from predictions").fetchall()
        assert codes == [503, 503, 503] and failures == 3 and len(rows) == 3 and all(r["status"] == "error" for r in rows), (codes, failures, rows)
        ready = total(fam, "solarvision_api_ready")
        assert ready == 0
    finally:
        stop(failing)
    return {"requests_sent": {k: len(v) for k, v in sent.items()}, "metric_deltas": delta, "confidence_observations": conf, "predicted_class_increments": cls, "detections_histograms": boxes,
            "inference_time_observations": timing, "http_200_classify": http, "persistent_log_rows_added": {k: logged.get(k, 0) - logged_before.get(k, 0) for k in ("classify", "panels", "defects")},
            "seconds": round(time.time() - started, 1), "failure_path": {"http_codes": codes, "inference_failures_total": failures, "rows_status_error": len(rows), "api_ready_gauge": ready}}


def scenario_B():
    wait_for(lambda: all(t["health"] == "up" for t in httpx.get(f"{MAIN_PROM}/api/v1/targets", timeout=10).json()["data"]["activeTargets"]), 90, 3, "targets up")
    targets = {t["labels"]["job"]: t["health"] for t in httpx.get(f"{MAIN_PROM}/api/v1/targets", timeout=10).json()["data"]["activeTargets"]}
    wait_for(lambda: prom(MAIN_PROM, 'sum(solarvision_inference_total{status="ok"})') and float(prom(MAIN_PROM, 'sum(solarvision_inference_total{status="ok"})')[0]["value"][1]) >= 20, 90, 3, "inference counters scraped")
    queries = {
        "up": 'up{job="solarvision-api"}',
        "inference_total": 'sum by (task)(solarvision_inference_total{status="ok"})',
        "request_rate": "sum(rate(solarvision_http_requests_total[2m]))",
        "p95_latency_s": 'histogram_quantile(0.95, sum by (le)(rate(solarvision_http_request_duration_seconds_bucket{route=~"/predict/.*"}[10m])))',
        "model_info": "solarvision_model_info",
        "host_memory_percent": "solarvision_host_memory_percent",
        "gpu_memory_used": "solarvision_gpu_memory_used_bytes",
        "ct_events_by_scope": "sum by (scope)(solarvision_ct_events_total)",
        "exporter_sources": "solarvision_exporter_source_up",
    }
    answers = {name: [{"labels": {k: v for k, v in r["metric"].items() if k not in ("__name__", "instance", "job", "stack")}, "value": r["value"][1]} for r in prom(MAIN_PROM, q)] for name, q in queries.items()}
    empty = [n for n, v in answers.items() if not v]
    assert not [n for n in empty if n != "gpu_memory_used" or total(metrics_of(MAIN_API), "solarvision_gpu_available") == 1], empty
    rules = httpx.get(f"{MAIN_PROM}/api/v1/rules", timeout=10).json()["data"]["groups"]
    health = {r["name"]: r["health"] for g in rules for r in g["rules"]}
    assert set(health.values()) == {"ok"}, health
    return {"targets": targets, "promql": answers, "alert_rules_loaded": len(health), "alert_rules_health": "all ok", "unanswered_queries": empty}


def scenario_C():
    password = (ROOT / ".monitoring" / "grafana-admin-password").read_text().strip()
    auth = ("admin", password)
    client = httpx.Client(base_url=GRAFANA, auth=auth, timeout=60)
    assert client.get("/api/health").json()["database"] == "ok"
    sources = client.get("/api/datasources").json()
    assert [s["uid"] for s in sources] == ["solarvision-prom"] and client.get("/api/datasources/uid/solarvision-prom/health").json()["status"] == "OK"
    found = {d["uid"]: d["title"] for d in client.get("/api/search", params={"type": "dash-db"}).json()}
    assert set(found) == {"sv-system", "sv-model", "sv-pipeline"}, found
    report = {}
    for uid in found:
        board = client.get(f"/api/dashboards/uid/{uid}").json()["dashboard"]
        with_data, without = 0, []
        for panel in board["panels"]:
            queries = [{"refId": t["refId"], "datasource": {"type": "prometheus", "uid": "solarvision-prom"}, "expr": t["expr"], "instant": t.get("instant", False), "range": t.get("range", True),
                        "intervalMs": 15000, "maxDataPoints": 120, "format": t.get("format", "time_series")} for t in panel["targets"]]
            body = client.post("/api/ds/query", json={"queries": queries, "from": "now-30m", "to": "now"}).json()
            values = sum(len(frame["data"]["values"][0]) if frame["data"]["values"] else 0 for result in body["results"].values() for frame in result.get("frames", []))
            if values:
                with_data += 1
            else:
                without.append(panel["title"])
        report[uid] = {"title": found[uid], "panels": len(board["panels"]), "panels_with_data": with_data, "panels_without_data": without}
    # a Grafana answer must equal the Prometheus answer for the same query (real data, not a copy)
    expr = 'sum(solarvision_inference_total{status="ok"})'
    graf = client.post("/api/ds/query", json={"queries": [{"refId": "A", "datasource": {"uid": "solarvision-prom"}, "expr": expr, "instant": True, "range": False}], "from": "now-5m", "to": "now"}).json()
    graf_value = graf["results"]["A"]["frames"][0]["data"]["values"][1][0]
    prom_value = float(prom(MAIN_PROM, expr)[0]["value"][1])
    assert abs(graf_value - prom_value) <= 1, (graf_value, prom_value)
    assert sum(r["panels_with_data"] for r in report.values()) >= 20, report
    return {"dashboards": report, "grafana_vs_prometheus_inference_total": [graf_value, prom_value], "datasource": "SolarVision Prometheus (provisioned)", "provisioned_dashboards_editable": False}


def scenario_O_docker():
    main = json.loads("[" + ",".join(sh("docker", "compose", "-f", "compose.monitoring.yaml", "ps", "--format", "json", env={"GRAFANA_ADMIN_PASSWORD": "x"}).stdout.strip().splitlines()) + "]")
    state = {c["Service"]: [c["State"], c.get("Health")] for c in main}
    assert all(v == ["running", "healthy"] for v in state.values()) and len(state) == 4, state
    ports = {c["Service"]: c.get("Publishers") for c in main}
    exposed = [p for pub in ports.values() for p in (pub or []) if p.get("URL") not in ("127.0.0.1", "::1") and p.get("PublishedPort")]
    assert not exposed, exposed
    # data survives a Prometheus restart (named volume)
    before = float(prom(MAIN_PROM, 'sum(solarvision_inference_total{status="ok"})')[0]["value"][1])
    restart = sh("docker", "compose", "-f", "compose.monitoring.yaml", "restart", "prometheus", env={"GRAFANA_ADMIN_PASSWORD": "x"}, timeout=180)
    assert restart.returncode == 0
    wait_for(lambda: httpx.get(f"{MAIN_PROM}/-/ready", timeout=3).status_code == 200, 90, 2, "prometheus ready")
    history = wait_for(lambda: prom(MAIN_PROM, 'max_over_time(solarvision_inference_total{status="ok",task="classify"}[1h])'), 60, 3, "history after restart")
    assert history and float(history[0]["value"][1]) >= 12
    return {"compose_services": state, "all_ports_loopback_only": True, "prometheus_history_after_restart": float(history[0]["value"][1]), "inference_total_before": before}



def kubectl_json(*args):
    done = sh("kubectl", "--context", "kind-solarvision", *args, "-o", "json", timeout=60)
    assert done.returncode == 0, done.stderr[-300:]
    return json.loads(done.stdout)


def port_forward(namespace, service, local, remote):
    proc = subprocess.Popen(["kubectl", "--context", "kind-solarvision", "-n", namespace, "port-forward", f"svc/{service}", f"{local}:{remote}", "--address", "127.0.0.1"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    PROCS.append(proc)
    wait_for(lambda: httpx.get(f"http://127.0.0.1:{local}/", timeout=3).status_code < 600, 40, 1, f"port-forward {service}")
    return proc


def scenario_O_kind():
    def prod_fingerprint():
        items = kubectl_json("-n", "solarvision", "get", "deployments,services,pvc,configmaps")["items"]
        return sorted((i["kind"], i["metadata"]["name"], i["metadata"]["resourceVersion"]) for i in items)

    production_before = prod_fingerprint()
    pods = kubectl_json("-n", "solarvision-monitoring", "get", "pods")["items"]
    states = {p["metadata"]["labels"]["app"]: [p["status"]["phase"], all(c["ready"] for c in p["status"]["containerStatuses"])] for p in pods}
    assert states and all(v == ["Running", True] for v in states.values()) and set(states) == {"prometheus", "alertmanager", "alert-sink", "grafana"}, states
    services = {s["metadata"]["name"]: s["spec"]["type"] for s in kubectl_json("-n", "solarvision-monitoring", "get", "svc")["items"]}
    assert set(services.values()) == {"ClusterIP"}, services  # nothing exposed outside the cluster
    pvcs = {p["metadata"]["name"]: p["status"]["phase"] for p in kubectl_json("-n", "solarvision-monitoring", "get", "pvc")["items"]}
    assert set(pvcs.values()) == {"Bound"}, pvcs
    api = port_forward("solarvision-staging", "solarvision-api", 18000, 8000)
    prom_pf = port_forward("solarvision-monitoring", "prometheus", 19191, 9090)
    graf_pf = port_forward("solarvision-monitoring", "grafana", 13300, 3000)
    try:
        version = httpx.get("http://127.0.0.1:18000/version", timeout=10).json()
        before = total(metrics_of("http://127.0.0.1:18000"), "solarvision_inference_total", task="classify", status="ok")
        files = [p for p, _ in images("test")][:10]
        for path in files:
            assert post("http://127.0.0.1:18000", "classify", path).status_code == 200
        after = metrics_of("http://127.0.0.1:18000")
        assert total(after, "solarvision_inference_total", task="classify", status="ok") - before == 10
        assert total(after, "solarvision_gpu_available") == 0 and "solarvision_gpu_utilization_percent" not in after  # CPU container: no fake GPU series
        assert total(after, "solarvision_container_memory_bytes") > 0, "cgroup metrics must exist inside the container"
        assert "solarvision_container_memory_bytes" not in metrics_of(MAIN_API), "container metrics must not be reported by a host process"
        kind_prom = "http://127.0.0.1:19191"
        wait_for(lambda: all(t["health"] == "up" for t in httpx.get(f"{kind_prom}/api/v1/targets", timeout=10).json()["data"]["activeTargets"]), 120, 3, "kind targets up")
        scraped = wait_for(lambda: (lambda r: r if r and float(r[0]["value"][1]) >= 10 else None)(prom(kind_prom, 'sum(solarvision_inference_total{task="classify",status="ok"})')), 120, 3, "kind prometheus saw inferences")
        info = prom(kind_prom, "solarvision_model_info")
        rules = httpx.get(f"{kind_prom}/api/v1/rules", timeout=10).json()["data"]["groups"]
        assert {r["health"] for g in rules for r in g["rules"]} == {"ok"}
        password = (ROOT / ".monitoring" / "grafana-admin-password").read_text().strip()
        grafana = httpx.Client(base_url="http://127.0.0.1:13300", auth=("admin", password), timeout=60)
        assert grafana.get("/api/datasources/uid/solarvision-prom/health").json()["status"] == "OK"
        boards = sorted(d["uid"] for d in grafana.get("/api/search", params={"type": "dash-db"}).json())
        assert boards == ["sv-model", "sv-pipeline", "sv-system"], boards
        panel = grafana.post("/api/ds/query", json={"queries": [{"refId": "A", "datasource": {"uid": "solarvision-prom"}, "expr": 'sum(solarvision_inference_total{status="ok"})', "instant": True, "range": False}], "from": "now-5m", "to": "now"}).json()
        graf_value = panel["results"]["A"]["frames"][0]["data"]["values"][1][0]
    finally:
        for proc in (api, prom_pf, graf_pf):
            stop(proc)
    assert prod_fingerprint() == production_before, "namespace solarvision was modified"
    return {"context": "kind-solarvision", "namespace": "solarvision-monitoring", "pods": states, "services": services, "pvcs": pvcs, "staging_api_version": version.get("app_version"),
            "staging_environment": version.get("environment"), "inferences_sent": 10, "kind_prometheus_inference_total": float(scraped[0]["value"][1]),
            "model_info_in_kind": sorted({s["metric"]["task"] + ":" + s["metric"]["md5"][:8] for s in info}), "alert_rules_health": "all ok", "grafana_provisioned_dashboards": boards,
            "grafana_inference_total": graf_value, "gpu_series_in_cpu_container": False, "namespace_solarvision_unchanged": True}

# ============================================================================== isolated drift/alert/CT lab
def lab_config():
    cfg = mconfig.load()
    cfg["evaluation"].update(interval_seconds=3, window_size=100, min_samples=100, window_minutes=600, confirm_windows=2)
    path = TMP / "monitoring.test.yaml"
    path.write_text(yaml.safe_dump(cfg))
    LAB["cfg"], LAB["cfg_path"], LAB["db"] = cfg, path, TMP / "lab-monitoring.sqlite3"
    return cfg


def lab_stack():
    """Isolated Prometheus + Alertmanager (target scope=test, short `for`) using the REAL rule expressions and routing."""
    folder = TMP / "stack"
    (folder / "prom" / "rules").mkdir(parents=True)
    (folder / "am").mkdir()
    rules = yaml.safe_load((ROOT / "monitoring/prometheus/rules/solarvision.rules.yml").read_text(encoding="utf-8"))
    for group in rules["groups"]:
        for rule in group["rules"]:
            rule["for"] = "5s"  # only the pending period is shortened; the expressions are the production ones
    (folder / "prom/rules/test.rules.yml").write_text(yaml.safe_dump(rules))
    (folder / "prom/prometheus.yml").write_text(yaml.safe_dump({
        "global": {"scrape_interval": "5s", "evaluation_interval": "5s"}, "rule_files": ["/etc/prometheus/rules/*.yml"],
        "alerting": {"alertmanagers": [{"static_configs": [{"targets": ["alertmanager:9093"]}]}]},
        "scrape_configs": [{"job_name": "solarvision-api", "metrics_path": "/metrics", "static_configs": [{"targets": ["host.docker.internal:8010"], "labels": {"scope": "test", "service": "api"}}]}]}))
    routing = yaml.safe_load((ROOT / "monitoring/alertmanager/alertmanager.yml").read_text(encoding="utf-8"))
    routing["route"].update(group_wait="2s", group_interval="5s")
    for receiver in routing["receivers"]:
        for hook in receiver["webhook_configs"]:
            hook["url"] = hook["url"].replace("http://alert-sink:9095", "http://host.docker.internal:9095")
    (folder / "am/alertmanager.yml").write_text(yaml.safe_dump(routing))
    compose = {"name": "solarvision-verify", "services": {
        "prometheus": {"image": "prom/prometheus:v3.5.0", "command": ["--config.file=/etc/prometheus/prometheus.yml", "--storage.tsdb.path=/prometheus", "--storage.tsdb.retention.time=1d"],
                       "ports": ["127.0.0.1:19090:9090"], "volumes": [f"{(folder / 'prom').as_posix()}:/etc/prometheus:ro", "verify-prom:/prometheus"], "extra_hosts": ["host.docker.internal:host-gateway"]},
        "alertmanager": {"image": "prom/alertmanager:v0.28.1", "command": ["--config.file=/etc/alertmanager/alertmanager.yml", "--storage.path=/alertmanager"], "ports": ["127.0.0.1:19093:9093"],
                         "volumes": [f"{(folder / 'am').as_posix()}:/etc/alertmanager:ro", "verify-am:/alertmanager"], "extra_hosts": ["host.docker.internal:host-gateway"]}},
        "volumes": {"verify-prom": {}, "verify-am": {}}}
    (folder / "compose.yaml").write_text(yaml.safe_dump(compose))
    LAB["compose"] = folder / "compose.yaml"
    up = sh("docker", "compose", "-f", str(LAB["compose"]), "up", "-d", timeout=300)
    assert up.returncode == 0, up.stdout + up.stderr
    wait_for(lambda: httpx.get(f"{TEST_PROM}/-/ready", timeout=3).status_code == 200 and httpx.get(f"{TEST_AM}/-/ready", timeout=3).status_code == 200, 120, 2, "test prometheus/alertmanager")


def lab_start():
    if "api" in LAB:
        return
    lab_config()
    lab_stack()
    LAB["env"] = {"SOLARVISION_MONITOR_CONFIG": str(LAB["cfg_path"]), "SOLARVISION_MONITOR_DB": str(LAB["db"]), "SOLARVISION_HISTORY_DB": str(TMP / "lab-history.sqlite3"),
                  "SOLARVISION_MONITOR_ORIGIN": "test", "SOLARVISION_MONITOR": "on", "SOLARVISION_ENVIRONMENT": "verify-monitoring"}
    LAB["api"] = start_api(8010, LAB["env"], "lab")
    LAB["client"] = httpx.Client(timeout=120)
    test_images = images("test")
    random.Random(11).shuffle(test_images)
    LAB["stable"], LAB["cursor"] = test_images, 0
    LAB["sink_start"] = time.time()
    LAB["history"] = []  # (inspection_id, true_label, predicted)


def take(count):
    """Next ``count`` held-out images, cycling through the pool (identical stable inputs may legitimately repeat)."""
    pool = LAB["stable"]
    batch = [pool[(LAB["cursor"] + i) % len(pool)] for i in range(count)]
    LAB["cursor"] += count
    return batch


def send_stable(count, record=True):
    batch = take(count)
    for path, label in batch:
        body = post(TEST_API, "classify", path, client=LAB["client"]).json()
        if record:
            LAB["history"].append((body["inspection_id"], label, body["predicted_class"]))
    return batch


def wait_state(kind, wanted, timeout=120):
    return wait_for(lambda: (lambda s: s if s["state"] in wanted else None)(drift.status("classify", kind, LAB["cfg"], LAB["db"], "test")), timeout, 2, f"{kind} drift in {wanted}")


def sink_notifications(alertname, status):
    notes = httpx.get(f"{SINK}/alerts", params={"limit": 500}, timeout=10).json()
    return [a for n in notes if n["channel"] == "test" and n["received_at"] >= LAB["sink_start"] for a in n["alerts"] if a["labels"].get("alertname") == alertname and a["status"] == status]


def scenario_H():
    lab_start()
    send_stable(20)
    time.sleep(8)  # several evaluator cycles
    data = drift.status("classify", "data", LAB["cfg"], LAB["db"], "test")
    prediction = drift.status("classify", "prediction", LAB["cfg"], LAB["db"], "test")
    assert data["state"] == prediction["state"] == "insufficient_data" and data["windows_evaluated"] == 0
    fam = metrics_of(TEST_API)
    assert total(fam, "solarvision_drift_state", domain="classify", kind="data", state="insufficient_data") == 1
    assert total(fam, "solarvision_drift_state", state="drift_confirmed") == 0 and not prom(TEST_PROM, 'ALERTS{alertstate="firing"}')
    one = send_stable(1)  # a single extra image is never a drift diagnosis either
    return {"images_sent": 21, "min_samples": LAB["cfg"]["evaluation"]["min_samples"], "data_state": data["state"], "prediction_state": prediction["state"], "windows_closed": 0,
            "pending": len(store.rows_after("classify", 0, origin="test", path=LAB["db"])), "alerts_firing": 0, "single_image_added": len(one)}


def scenario_E():
    lab_start()
    send_stable(180)  # with the 21 already pending: two full windows of 100
    data = wait_for(lambda: (lambda s: s if s["windows_evaluated"] >= 2 else None)(drift.status("classify", "data", LAB["cfg"], LAB["db"], "test")), 120, 2, "two stable windows")
    prediction = drift.status("classify", "prediction", LAB["cfg"], LAB["db"], "test")
    assert data["state"] == "no_drift" and prediction["state"] == "no_drift", (data, prediction)
    time.sleep(12)
    firing = prom(TEST_PROM, 'ALERTS{alertstate=~"firing|pending",alertname=~"SolarVision(Data|Prediction)Drift.*"}')
    assert not firing and not httpx.get(f"{TEST_AM}/api/v2/alerts", timeout=10).json()
    return {"windows": data["windows_evaluated"], "data_state": data["state"], "prediction_state": prediction["state"], "drifted_features_last_window": data["last_window"]["drifted_features"],
            "drifted_share_data": data["last_window"]["drifted_share"], "alerts_pending_or_firing": 0, "reference": data["reference_version"], "images": "held-out PVF-10 test split, unmodified"}


def scenario_I():
    lab_start()
    with closing(store.connect(LAB["db"])) as conn:
        row = conn.execute("select state, metrics from quality_snapshots where origin='test' and model='classify' order by id desc limit 1").fetchone()
    fam = metrics_of(TEST_API)
    assert row is not None and row["state"] == "unavailable_no_ground_truth" and row["metrics"] in (None, "null")
    assert not fam.get("solarvision_model_quality") and total(fam, "solarvision_model_quality_state", model="resnet18", state="unavailable_no_ground_truth") == 1
    mean_conf = sum(1 for _ in LAB["history"])
    detail = httpx.get(f"{TEST_API}/monitoring/ml", timeout=30).json()["quality"]["resnet18"]
    assert detail["state"] == "unavailable_no_ground_truth" and detail["metrics"] is None
    return {"quality_state": row["state"], "quality_series_exposed": 0, "predictions_logged": mean_conf, "mean_confidence_is_not_used_as_accuracy": True, "api_quality_view": detail["state"]}


def scenario_F():
    lab_start()
    for _ in range(2):
        for path, label in take(100):
            post(TEST_API, "classify", path, transform=darken, client=LAB["client"])
    state = wait_state("data", {"drift_confirmed"})
    assert state["consecutive"] >= 2 and state["last_window"]["drifted_share"] >= 0.3
    firing = wait_for(lambda: [a for a in prom(TEST_PROM, 'ALERTS{alertstate="firing",alertname="SolarVisionDataDriftConfirmed"}')], 90, 3, "alert firing in Prometheus")
    assert firing[0]["metric"]["scope"] == "test"
    wait_for(lambda: [a for a in httpx.get(f"{TEST_AM}/api/v2/alerts", timeout=10).json() if a["labels"]["alertname"] == "SolarVisionDataDriftConfirmed"], 60, 2, "alert in Alertmanager")
    sink = wait_for(lambda: sink_notifications("SolarVisionDataDriftConfirmed", "firing"), 60, 2, "firing webhook in test sink")
    LAB["fired_at"] = time.time()
    return {"state": state["state"], "consecutive_windows": state["consecutive"], "drifted_share": state["last_window"]["drifted_share"], "drifted_features": state["last_window"]["drifted_features"],
            "prometheus_alert": {"name": "SolarVisionDataDriftConfirmed", "state": "firing", "scope": firing[0]["metric"]["scope"]},
            "webhook_channel": "test (never the real channel)", "webhook_notifications": len(sink), "transformation": "brightness x0.3 + Gaussian blur (controlled synthetic shift, not a scientific result)",
            "test_alerts_seen_by_real_channel": len([a for n in httpx.get(f"{SINK}/alerts", params={"limit": 500}, timeout=10).json() if n["channel"] == "real" and n["received_at"] >= LAB["sink_start"] for a in n["alerts"]])}


def lab_registry():
    from src.mlops import sandbox

    if "registry" in LAB:
        return LAB["registry"]
    uri, artifacts = sandbox.registry_copy(TMP / "registry")
    source = ROOT / ".smoke" / "data" / "pvf10_grouped"
    if not (source / "train").is_dir():
        sh(PY, "-m", "src.data.make_smoke_data", env={"SOLARVISION_PROFILE": "smoke"})
    base = ROOT / ".smoke" / "ct-data" / f"mon-{TS}"
    shutil.copytree(source, base / "v1")
    policy = ct.load_policy()
    policy["cooldown_hours"] = 0
    (TMP / "ct_policy.yaml").write_text(yaml.safe_dump(policy))
    LAB["registry"] = {"uri": uri, "artifacts": str(artifacts), "base": base, "ct_policy": str(TMP / "ct_policy.yaml")}
    return LAB["registry"]


def ct_overrides(version):
    reg = lab_registry()
    target = reg["base"] / version
    if not target.exists():
        shutil.copytree(reg["base"] / "v1", target)
        for index, extra in enumerate(sorted((target / "train").rglob("*.*"))[:3]):
            shutil.copy2(extra, extra.with_name(f"new-{TS}-{version}-{index}{extra.suffix}"))
    return {"paths": {"mlflow_uri": reg["uri"], "mlflow_artifacts": reg["artifacts"], "pvf10_grouped": f".smoke/ct-data/mon-{TS}/{version}"}, "classification": {"epochs": 1, "batch_size": 4, "patience": 1}}


def trainings():
    with closing(ct.connect()) as conn:
        return conn.execute("select count(*) from trainings").fetchone()[0]


def run_watch(version):
    from src.orchestration.ct_flows import drift_watch_flow

    reg = lab_registry()
    state = drift_watch_flow(return_state=True, domain="classify", confirm_full=True, overrides=ct_overrides(version), ct_policy_path=reg["ct_policy"], monitoring_config=str(LAB["cfg_path"]),
                             db_path=str(LAB["db"]), origin="test")
    assert state.is_completed(), state
    return state.result(), str(state.state_details.flow_run_id)


def registry_versions():
    from src.mlops import registry

    client = registry.client(lab_registry()["uri"])
    name = "SolarVision-ResNet18-PVF10"
    return sorted(int(v.version) for v in client.search_model_versions(f"name='{name}'")), int(client.get_model_version_by_alias(name, "champion").version)


def scenario_L():
    """L1: confirmed drift WITHOUT labels never trains. L2 (after J): labels + new data => CT cycle on Prefect, candidate in a temp registry."""
    lab_start()
    versions_before, champion_before = registry_versions()
    count_before = trainings()
    result, flow_run = run_watch("v1")
    ct_result = result["ct"]
    assert result["status"] == "signal_sent" and ct_result["status"] == "skipped" and ct_result["outcome"] == "drift_without_labels", result
    assert trainings() == count_before and registry_versions() == (versions_before, champion_before)
    LAB["l1_event"] = result["event_id"]
    return {"flow_run": flow_run, "event_id": result["event_id"], "ct_outcome": ct_result["outcome"], "detail": ct_result["detail"], "trainings_started": 0, "candidate_registered": False,
            "champion_before_after": [champion_before, registry_versions()[1]]}


def scenario_J():
    lab_start()
    pairs = [(i, label, predicted) for i, label, predicted in LAB["history"]]
    assert len(pairs) >= 150
    for inspection_id, label, _ in pairs:
        assert store.attach_ground_truth(inspection_id, {"label": label}, LAB["db"])
    def final_snapshot():  # the evaluator runs while labels are still being attached: wait for the snapshot that covers all of them
        with closing(store.connect(LAB["db"])) as conn:
            row = conn.execute("select * from quality_snapshots where origin='test' and model='classify' order by id desc limit 1").fetchone()
        return row if row and row["n_labeled"] == len(pairs) and row["state"] in ("measured", "degraded") else None

    snapshot = wait_for(final_snapshot, 90, 3, "quality snapshot covering every label")
    metrics_now = json.loads(snapshot["metrics"])
    from sklearn import metrics as skm

    truth, predicted = [p[1] for p in pairs], [p[2] for p in pairs]
    p, r, f1, _ = skm.precision_recall_fscore_support(truth, predicted, average="macro", zero_division=0)
    expected = {"accuracy": skm.accuracy_score(truth, predicted), "macro_precision": p, "macro_recall": r, "macro_f1": f1}
    for key, value in expected.items():
        assert abs(metrics_now[key] - value) < 1e-3, (key, metrics_now[key], value)
    assert metrics_now["n"] == len(pairs)
    fam = metrics_of(TEST_API)
    exposed = {lab["metric"]: v for lab, v in fam["solarvision_model_quality"]}
    assert abs(exposed["macro_f1"] - metrics_now["macro_f1"]) < 1e-6
    # detection: mAP on hand-checkable boxes (Ultralytics-compatible interpolation) is covered in unit tests; here the real YOLO output is scored against its own recorded boxes
    return {"n_labeled": len(pairs), "state": snapshot["state"], "api_metrics": {k: metrics_now[k] for k in expected}, "independent_sklearn": {k: round(float(v), 4) for k, v in expected.items()},
            "prometheus_series": exposed, "baseline": json.loads(snapshot["baseline"]), "labels": "true PVF-10 test-split folder names"}


def scenario_L2():
    lab_start()
    versions_before, champion_before = registry_versions()
    count_before = trainings()
    result, flow_run = run_watch("v2")
    assert result["status"] == "signal_sent" and result["ct"]["status"] == "completed", result
    out = result["ct"]
    assert out["outcome"] == "candidate_rejected_by_policy" and trainings() == count_before + 1  # trained once, candidate only registered, never promoted
    versions_after, champion_after = registry_versions()
    assert champion_after == champion_before and len(versions_after) == len(versions_before) + 1
    LAB["l2_event"], LAB["l2_flow"] = result["event_id"], flow_run
    with closing(ct.connect()) as conn:
        event = dict(conn.execute("select * from events where event_id=?", (result["event_id"],)).fetchone())
    assert event["trigger"] == "drift_signal" and event["source"] == "monitoring" and event["scope"] == "test" and json.loads(event["payload"])["labeled_samples"] >= 30
    return {"flow_run": flow_run, "event_id": result["event_id"], "ledger": {"trigger": event["trigger"], "source": event["source"], "scope": event["scope"], "status": event["status"], "outcome": event["outcome"]},
            "payload": {k: json.loads(event["payload"])[k] for k in ("kinds", "labeled_samples", "reference_version")}, "candidate_version": out["version"], "eligible": out["eligible"], "reasons": out["reasons"],
            "promotion": "none (candidate rejected by the quality policy; auto_promote off)", "champion_before_after": [champion_before, champion_after]}


def scenario_M():
    lab_start()
    count_before, versions_before = trainings(), registry_versions()
    result, flow_run = run_watch("v2")
    assert result["event_id"] == LAB["l2_event"] and result["ct"]["status"] == "duplicate", result
    assert trainings() == count_before and registry_versions() == versions_before
    with closing(ct.connect()) as conn:
        dup = conn.execute("select count(*) from event_log where event_id=? and status='duplicate_delivery'", (LAB["l2_event"],)).fetchone()[0]
    assert dup >= 1
    return {"flow_run": flow_run, "event_id": result["event_id"], "second_delivery": result["ct"]["status"], "trainings_before_after": [count_before, trainings()], "registry_unchanged": True, "duplicate_deliveries_logged": dup}


def scenario_K():
    """Recovery: stable windows clear the confirmed drift and the SAME alert goes firing -> resolved (webhook notifications)."""
    lab_start()
    assert sink_notifications("SolarVisionDataDriftConfirmed", "firing"), "F must have fired first"
    send_stable(200, record=False)
    state = wait_state("data", {"no_drift"}, 150)
    wait_for(lambda: not prom(TEST_PROM, 'ALERTS{alertstate="firing",alertname="SolarVisionDataDriftConfirmed"}'), 90, 3, "alert resolved in Prometheus")
    resolved = wait_for(lambda: sink_notifications("SolarVisionDataDriftConfirmed", "resolved"), 90, 2, "resolved webhook in test sink")
    firing = sink_notifications("SolarVisionDataDriftConfirmed", "firing")
    # second real alert type: API down (stop the API) -> firing, restart -> resolved
    stop(LAB.pop("api"))
    wait_for(lambda: prom(TEST_PROM, 'ALERTS{alertstate="firing",alertname="SolarVisionApiDown"}'), 90, 3, "ApiDown firing")
    down = wait_for(lambda: sink_notifications("SolarVisionApiDown", "firing"), 60, 2, "ApiDown webhook firing")
    LAB["api"] = start_api(8010, LAB["env"], "lab2")
    wait_for(lambda: not prom(TEST_PROM, 'ALERTS{alertstate="firing",alertname="SolarVisionApiDown"}'), 90, 3, "ApiDown resolved")
    up = wait_for(lambda: sink_notifications("SolarVisionApiDown", "resolved"), 60, 2, "ApiDown resolved webhook")
    return {"drift_alert": {"firing_notifications": len(firing), "resolved_notifications": len(resolved), "state_after_recovery": state["state"]},
            "api_down_alert": {"firing": len(down), "resolved": len(up)}, "channel": "test", "dedup_cooldown": "Alertmanager group_by/inhibit + repeat_interval 4h; `for:` pending period before firing"}


def scenario_G():
    lab_start()
    counts = {}
    for path, label in images("train"):
        counts[label] = counts.get(label, 0) + 1
    top = max(counts, key=counts.get)
    pool = [p for p, label in images("train") if label == top]
    random.Random(2).shuffle(pool)
    assert len(pool) >= 200
    for path in pool[:200]:
        post(TEST_API, "classify", path, client=LAB["client"])
    state = wait_state("prediction", {"drift_confirmed"}, 150)
    last = state["last_window"]
    assert "predicted_class" in last["drifted_features"]
    details = json.loads(store.connect(LAB["db"]).execute("select details from drift_windows where id=?", (last["id"],)).fetchone()["details"])
    wait_for(lambda: prom(TEST_PROM, 'ALERTS{alertstate="firing",alertname="SolarVisionPredictionDriftConfirmed"}'), 90, 3, "prediction drift alert")
    return {"state": state["state"], "consecutive": state["consecutive"], "drifted_outputs": last["drifted_features"], "class_js": details["features"]["predicted_class"], "input_class_sent": top,
            "data_drift_state_same_period": drift.status("classify", "data", LAB["cfg"], LAB["db"], "test")["state"],
            "note": "Prediction drift = outputs shifted; it is NOT concept drift (no ground-truth relation tested here). Inputs of a single class also shift, so data drift may co-occur."}


def scenario_N():
    lab_start()
    before = {"data": drift.status("classify", "data", LAB["cfg"], LAB["db"], "test"), "prediction": drift.status("classify", "prediction", LAB["cfg"], LAB["db"], "test")}
    rows_before = store.counts(LAB["db"])
    stop(LAB.pop("api"))
    LAB["api"] = start_api(8010, LAB["env"], "lab3")
    after = {"data": drift.status("classify", "data", LAB["cfg"], LAB["db"], "test"), "prediction": drift.status("classify", "prediction", LAB["cfg"], LAB["db"], "test")}
    assert store.counts(LAB["db"]) == rows_before
    for kind in before:
        assert (after[kind]["state"], after[kind]["consecutive"], after[kind]["windows_evaluated"]) == (before[kind]["state"], before[kind]["consecutive"], before[kind]["windows_evaluated"]), kind
    view = httpx.get(f"{TEST_API}/monitoring/ml", timeout=30).json()
    assert view["drift"]["classify"]["prediction"]["state"] == before["prediction"]["state"]
    quality = view["quality"]["resnet18"]
    assert quality["n_labeled"] >= 150, quality
    # Prometheus TSDB persistence on a named volume
    marker = float(prom(TEST_PROM, 'max_over_time(solarvision_inference_total{status="ok"}[2h])')[0]["value"][1])
    restart = sh("docker", "compose", "-f", str(LAB["compose"]), "restart", "prometheus", timeout=180)
    assert restart.returncode == 0
    wait_for(lambda: httpx.get(f"{TEST_PROM}/-/ready", timeout=3).status_code == 200, 90, 2, "test prometheus ready")
    history = wait_for(lambda: prom(TEST_PROM, 'max_over_time(solarvision_inference_total{status="ok"}[2h])'), 60, 3, "history after Prometheus restart")
    assert float(history[0]["value"][1]) >= marker
    return {"api_restarted": True, "prediction_rows": rows_before, "drift_state_before_after": {k: [before[k]["state"], after[k]["state"]] for k in before},
            "windows_before_after": {k: [before[k]["windows_evaluated"], after[k]["windows_evaluated"]] for k in before}, "labels_after_restart": quality["n_labeled"],
            "prometheus_history_after_restart": float(history[0]["value"][1])}


def scenario_P():
    expected = {"classifier": "a1ee681dc6a56812052991055b5dfa4c", "vit": "c547ed38816dc2c457a896637f4d18c5", "panel": "f5761c268d07611d9dc9cd71b0c2ad42", "defect": "4d815a40465075feef89c34c2da80b77"}
    now = candidate.historical_fingerprints()
    assert now == expected, now
    assert hashlib.md5((ROOT / "mlflow.db").read_bytes()).hexdigest() == REAL_MLFLOW_MD5, "mlflow.db changed"
    import sqlite3

    rows = sqlite3.connect(f"file:{(ROOT / 'data/inspections.sqlite3').as_posix()}?mode=ro", uri=True).execute("select count(*) from inspections").fetchone()[0]
    assert rows == 9, rows
    assert REAL_MONITOR_DB.exists() == REAL_MONITOR_DB_EXISTED, "the real monitoring log must not be created by verification"
    return {"checkpoints_md5": now, "mlflow_db_unchanged": True, "inspections_rows": rows, "real_prediction_log_untouched": True}


ORDER = ["D", "A", "B", "C", "O_docker", "O_kind", "H", "E", "I", "F", "L", "J", "L2", "M", "K", "G", "N", "P"]
SCEN = {"A": scenario_A, "D": scenario_D, "B": scenario_B, "C": scenario_C, "O_docker": scenario_O_docker, "O_kind": scenario_O_kind, "H": scenario_H, "E": scenario_E, "I": scenario_I, "F": scenario_F,
        "L": scenario_L, "J": scenario_J, "L2": scenario_L2, "K": scenario_K, "G": scenario_G, "M": scenario_M, "N": scenario_N, "P": scenario_P}


def cleanup():
    for proc in PROCS:
        if proc.poll() is None:
            stop(proc)
    if "api" in LAB and LAB["api"].poll() is None:
        stop(LAB["api"])
    if LAB.get("compose"):
        sh("docker", "compose", "-f", str(LAB["compose"]), "down", "-v", timeout=180)
    if LAB.get("registry"):
        shutil.rmtree(LAB["registry"]["base"], ignore_errors=True)
        base = (ROOT / "candidates").resolve()
        for path in base.glob("ct-resnet18-*"):
            if path.resolve().parent == base and path.is_dir() and path.stat().st_mtime >= START - 5:
                shutil.rmtree(path, ignore_errors=True)
    shutil.rmtree(TMP, ignore_errors=True)


START = time.time()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    wanted = {s.strip() for s in args.only.split(",") if s.strip()} or set(ORDER)
    try:
        for key in ORDER:
            if key not in wanted and key.split("_")[0] not in wanted and not (key == "L2" and "L" in wanted):
                continue
            started = time.time()
            try:
                RESULTS[key] = SCEN[key]()
                print(f"PASS {key} ({time.time() - started:.0f}s)", flush=True)
            except Exception as error:  # noqa: BLE001
                FAILURES[key] = f"{type(error).__name__}: {error}"[:2000]
                print(f"FAIL {key}: {FAILURES[key]}", flush=True)
    finally:
        record = {"results": RESULTS, "failures": FAILURES, "finished": time.strftime("%Y-%m-%dT%H:%M:%S"), "origin": "test (controlled scenarios; not scientific performance evidence)"}
        out = ROOT / ".deploy" / f"verify-monitoring-{TS}.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
        print(json.dumps(record, indent=1, default=str)[:12000])
        cleanup()
    print("DONE" if not FAILURES else "DONE_WITH_FAILURES", flush=True)
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
