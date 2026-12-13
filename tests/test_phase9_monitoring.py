"""Phase 9 unit tests: statistics, descriptors, prediction log, drift windows, supervised quality, Prometheus metrics, CT bridge,
exporter, alert rules and dashboards. No Docker, no network. Real-stack proofs are scripts/verify_monitoring.py."""

import json
import time
from pathlib import Path

import numpy as np
import pytest
import yaml

from src.monitoring import config, ct_bridge, drift, features, metrics, quality, store

ROOT = Path(__file__).resolve().parents[1]
CFG = config.load()
CFG["evaluation"].update(min_samples=30, window_size=40, window_minutes=1, confirm_windows=2)


def synthetic_rows(n, brightness=120.0, seed=0, task="classify", classes=None, confidence=0.9, start=1):
    rng = np.random.default_rng(seed)
    rows = []
    for index in range(n):
        level = float(rng.normal(brightness, 8))
        # A real brightness change moves several coherent descriptors at once (mean, channel means, range, histogram), not just one.
        centre = min(15, max(0, int(level / 16)))
        hist = np.full(16, 0.01)
        hist[centre] += 0.84
        values = {name: float(rng.normal(50, 5)) for name in features.FEATURES}
        values.update(brightness_mean=level, mean_red=level + float(rng.normal(0, 3)), mean_green=level + float(rng.normal(0, 3)), mean_blue=level + float(rng.normal(0, 3)),
                      dynamic_range=float(rng.normal(120 - abs(level - 128) * 0.5, 4)), width=224.0, height=224.0, aspect_ratio=1.0, hist=(hist / hist.sum()).tolist())
        rows.append({"features": values, "predicted_class": (classes or ["a"])[index % len(classes or ["a"])], "confidence": float(np.clip(rng.normal(confidence, 0.03), 0, 1))})
    return rows


@pytest.fixture
def lab(tmp_path):
    reference_rows = [r["features"] for r in synthetic_rows(300, seed=1, classes=["a", "b"])]
    predictions = [{"predicted_class": r["predicted_class"], "confidence": r["confidence"], "detections": None} for r in synthetic_rows(300, seed=1, classes=["a", "b"])]
    reference = drift.build_reference("classify", reference_rows, predictions, {"split": "unit-test"}, {"metric": "macro_f1", "value": 0.85, "source": "unit-test"})
    drift.save_reference(reference, tmp_path / "refs")
    import os
    os.environ["SOLARVISION_MONITOR_REFERENCES"] = str(tmp_path / "refs")
    return {"db": tmp_path / "m.sqlite3", "reference": reference, "time": time.time()}


def feed(lab, rows, offset=0.0):
    for index, row in enumerate(rows):
        store.record("classify", "ok", features=row["features"], predicted_class=row["predicted_class"], confidence=row["confidence"], origin="test",
                     ts=lab["time"] + offset + index * 0.001, path=lab["db"])


# ------------------------------------------------------------------------------------------------- statistics
def test_statistics_match_independent_implementations():
    scipy_stats = pytest.importorskip("scipy.stats")
    rng = np.random.default_rng(0)
    a, b = rng.normal(0, 1, 500), rng.normal(0.4, 1.2, 300)
    d, p = drift.ks_two_sample(a, b)
    ref = scipy_stats.ks_2samp(a, b, method="asymp")
    assert d == pytest.approx(ref.statistic) and p == pytest.approx(ref.pvalue, rel=0.05)
    edges = drift.bin_edges(a)
    assert drift.psi(drift.proportions(a, edges), drift.proportions(a, edges)) == pytest.approx(0, abs=1e-9)
    assert drift.psi(drift.proportions(a, edges), drift.proportions(b, edges)) > 0.05
    assert drift.js_divergence([1, 0], [1, 0]) == 0 and drift.js_divergence([1, 0], [0, 1]) == pytest.approx(1.0)
    assert drift.js_divergence([0.5, 0.5], [0.9, 0.1]) == pytest.approx(float(scipy_stats.entropy([0.5, 0.5], [0.7, 0.3], base=2) * 0 + _js_ref([0.5, 0.5], [0.9, 0.1])), rel=1e-6)


def _js_ref(p, q):
    scipy_spatial = pytest.importorskip("scipy.spatial.distance")
    return scipy_spatial.jensenshannon(p, q, base=2) ** 2


def test_constant_reference_feature_still_detects_a_shift():
    edges = drift.bin_edges([224.0] * 100)
    assert drift.psi(drift.proportions([224.0] * 100, edges), drift.proportions([640.0] * 100, edges)) > 1


def test_descriptors_are_small_and_contain_no_pixels():
    from PIL import Image

    image = Image.fromarray((np.random.default_rng(0).random((90, 140, 3)) * 255).astype("uint8"))
    described = features.describe(image)
    assert set(described) == {*features.FEATURES, "hist"} and len(described["hist"]) == features.HIST_BINS
    assert described["width"] == 140 and described["height"] == 90 and abs(sum(described["hist"]) - 1) < 1e-3
    assert len(json.dumps(described)) < 700  # a descriptor, never an image


# ------------------------------------------------------------------------------------------------ prediction log
def test_prediction_log_dedups_prunes_and_attaches_ground_truth(tmp_path):
    db = tmp_path / "log.sqlite3"
    assert store.record("classify", "ok", inspection_id="i1", features={"x": 1}, predicted_class="a", confidence=0.9, path=db) is True
    assert store.record("classify", "ok", inspection_id="i1", features={"x": 1}, predicted_class="a", confidence=0.9, path=db) is False  # no duplicate
    store.record("classify", "error", error_type="inference_error", path=db)
    store.record("classify", "ok", inspection_id="old", ts=time.time() - 200 * 86400, path=db)
    assert store.attach_ground_truth("i1", {"label": "a"}, db) is True and store.attach_ground_truth("missing", {"label": "a"}, db) is False
    assert store.prune(retention_days=90, max_rows=100, path=db) == 1  # only the 200-day-old row
    assert store.counts(db) == {"classify": 2}
    assert store.rows_after("classify", path=db)[0]["ground_truth"] == '{"label": "a"}'
    for index in range(10):
        store.record("classify", "ok", inspection_id=f"n{index}", path=db)
    store.prune(90, 5, db)
    assert store.counts(db)["classify"] <= 5 + 1  # cap applies to unlabelled rows; the labelled one is kept


# --------------------------------------------------------------------------------------------- drift windows
def test_stable_distribution_raises_no_drift_and_one_window_is_never_confirmed(lab):
    feed(lab, synthetic_rows(40, seed=10, classes=["a", "b"]))
    result = drift.run_once("classify", CFG, db_path=lab["db"], origin="test", now=lab["time"] + 1)
    assert result["data"]["state"] == "no_drift" and result["prediction"]["state"] == "no_drift"
    shifted = synthetic_rows(40, brightness=190, seed=11, classes=["a", "b"])
    feed(lab, shifted, offset=10)
    first = drift.run_once("classify", CFG, db_path=lab["db"], origin="test", now=lab["time"] + 20)
    assert first["data"]["state"] == "drift_suspected" and first["data"]["consecutive"] == 1  # one drifted window is not enough
    feed(lab, synthetic_rows(40, brightness=190, seed=12, classes=["a", "b"]), offset=30)
    second = drift.run_once("classify", CFG, db_path=lab["db"], origin="test", now=lab["time"] + 40)
    assert second["data"]["state"] == "drift_confirmed" and "brightness_mean" in second["data"]["last_window"]["drifted_features"]
    # drift state survives a "restart": nothing is held in memory, a new connection sees the same persisted windows
    assert drift.status("classify", "data", CFG, lab["db"], "test")["state"] == "drift_confirmed"
    feed(lab, synthetic_rows(40, seed=13, classes=["a", "b"]), offset=50)
    assert drift.run_once("classify", CFG, db_path=lab["db"], origin="test", now=lab["time"] + 60)["data"]["state"] == "no_drift"  # recovers


def test_insufficient_data_and_missing_reference_never_produce_a_diagnosis(lab, tmp_path, monkeypatch):
    feed(lab, synthetic_rows(10, brightness=250, seed=3, classes=["a"]))
    result = drift.run_once("classify", CFG, db_path=lab["db"], origin="test", now=lab["time"] + 5)
    assert result["data"]["state"] == "insufficient_data" and result["data"]["pending"] == 10
    assert drift.evaluate_data(lab["reference"], [], CFG)["state"] == "insufficient_data"
    monkeypatch.setenv("SOLARVISION_MONITOR_REFERENCES", str(tmp_path / "none"))
    assert drift.run_once("panels", CFG, db_path=lab["db"], origin="test")["data"]["state"] == "reference_missing"


def test_prediction_drift_detects_a_class_shift_without_any_input_change(lab):
    feed(lab, synthetic_rows(40, seed=20, classes=["a", "b"]))
    drift.run_once("classify", CFG, db_path=lab["db"], origin="test", now=lab["time"] + 1)
    for offset in (10, 30):
        feed(lab, synthetic_rows(40, seed=int(offset), classes=["b"], confidence=0.55), offset=offset)  # same inputs, different outputs
        result = drift.run_once("classify", CFG, db_path=lab["db"], origin="test", now=lab["time"] + offset + 5)
    assert result["prediction"]["state"] == "drift_confirmed" and result["data"]["state"] == "no_drift"
    assert "predicted_class" in result["prediction"]["last_window"]["drifted_features"]


def test_reference_without_outputs_reports_it_instead_of_guessing(lab):
    bare = drift.build_reference("classify", [r["features"] for r in synthetic_rows(60, seed=2)], None, {})
    assert drift.evaluate_prediction(bare, [{"predicted_class": "a", "confidence": 0.9}] * 50, "classify", CFG)["state"] == "reference_missing"


# -------------------------------------------------------------------------------------------------- quality
def test_classification_quality_matches_scikit_learn_and_is_explicitly_unavailable_without_labels():
    sklearn_metrics = pytest.importorskip("sklearn.metrics")
    truth = list("aabbccabcaabbccabcaabbccabcaabbcc")
    predicted = list("aabcccabbbaabbcbabcaabbcccbcaabbc")
    mine = quality.classification_metrics(truth, predicted)
    precision, recall, f1, _ = sklearn_metrics.precision_recall_fscore_support(truth, predicted, average="macro", zero_division=0)
    assert mine["accuracy"] == pytest.approx(sklearn_metrics.accuracy_score(truth, predicted), abs=1e-4)
    assert (mine["macro_precision"], mine["macro_recall"], mine["macro_f1"]) == pytest.approx((precision, recall, f1), abs=1e-4)
    rows = [{"predicted_class": p, "ground_truth": None, "confidence": 0.99} for p in predicted]
    unlabeled = quality.evaluate_model("classify", rows, CFG)
    assert unlabeled["state"] == "unavailable_no_ground_truth" and unlabeled["metrics"] is None  # confidence is never an accuracy
    few = [{"predicted_class": p, "ground_truth": json.dumps({"label": t})} for t, p in zip(truth[:5], predicted[:5])]
    assert quality.evaluate_model("classify", few, CFG)["state"] == "insufficient_labels"
    labelled = [{"predicted_class": p, "ground_truth": json.dumps({"label": t})} for t, p in zip(truth, predicted)]
    measured = quality.evaluate_model("classify", labelled, CFG, {"metric": "macro_f1", "value": 0.99, "source": "unit-test"})
    assert measured["state"] == "degraded" and measured["metrics"]["macro_f1"] == pytest.approx(f1, abs=1e-4)


def test_detection_map_matches_ultralytics_interpolation_and_known_cases():
    metrics_module = pytest.importorskip("ultralytics.utils.metrics")
    recall, precision = np.array([0.1, 0.4, 0.7, 1.0]), np.array([1.0, 0.8, 0.7, 0.6])
    assert quality.compute_ap(recall, precision) == pytest.approx(float(metrics_module.compute_ap(recall, precision)[0]))
    box = [10, 10, 50, 50]
    perfect = [([{"class_id": 0, "bbox_xyxy": box}], [{"class_id": 0, "confidence": 0.9, "bbox_xyxy": box}])] * 5
    # 101-point interpolation (as in Ultralytics) caps a perfect detector at 0.995
    assert quality.detection_metrics(perfect)["map50"] == pytest.approx(0.995) and quality.detection_metrics(perfect)["map50_95"] == pytest.approx(0.995)
    shifted = [([{"class_id": 0, "bbox_xyxy": box}], [{"class_id": 0, "confidence": 0.9, "bbox_xyxy": [20, 10, 60, 50]}])] * 5  # IoU = 0.6
    result = quality.detection_metrics(shifted)
    assert result["map50"] == pytest.approx(0.995) and 0 < result["map50_95"] < 0.5
    miss = [([{"class_id": 0, "bbox_xyxy": box}], [])] * 5
    assert quality.detection_metrics(miss)["map50"] == 0.0 and quality.detection_metrics([([], [])]) is None


# ------------------------------------------------------------------------------------- prometheus metrics
def test_metrics_use_bounded_labels_and_expose_only_real_gpu_series(monkeypatch):
    metrics.observe_http("POST", "/predict/classify", 200, 0.12)
    metrics.observe_http("GET", "unmatched", 404, 0.001)
    metrics.observe_prediction("classify", status="ok", seconds_total=0.2, inference_seconds=0.05, confidence=0.93, predicted_class="3")
    metrics.observe_prediction("panels", status="error", seconds_total=0.1, error_type="inference_error")
    text = metrics.render()[0].decode()
    assert 'solarvision_http_requests_total{method="POST",route="/predict/classify",status="200"}' in text
    assert 'route="unmatched"' in text and "solarvision_inference_failures_total" in text
    import re

    pairs = re.findall(r'(\w+)="([^"]*)"', "\n".join(line.split("{", 1)[1] for line in text.splitlines() if "{" in line and not line.startswith("#")))
    assert not {k for k, _ in pairs} & {"inspection_id", "filename", "file_name", "user_id", "user", "uuid", "path", "image"}  # no identifier-like label names
    assert not [v for k, v in pairs if re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-|\d{6,}", v) and k not in ("md5", "version", "le", "version_md5")]  # no id-like values (routes are templates)
    assert "solarvision_process_resident_memory_bytes" in text and "solarvision_host_memory_percent" in text
    if "solarvision_gpu_available 0.0" in text:  # GPU metrics disabled/unreadable => no placeholder series at all
        assert "solarvision_gpu_utilization_percent" not in text


def test_container_detection_covers_kubernetes_cgroup_v2(monkeypatch):
    """Regression: inside a Kind pod /.dockerenv is absent and /proc/1/cgroup is "0::/"; only the service-account env reveals the container."""
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.96.0.1")
    assert metrics._containerized() is True


def test_metrics_endpoint_counts_real_requests(tmp_path):
    from fastapi.testclient import TestClient

    from src.api import main as api

    client = TestClient(api.app)
    before = client.get("/metrics")
    assert before.status_code == 200 and before.headers["content-type"].startswith("text/plain")
    client.get("/health")
    body = client.get("/metrics").text
    assert 'solarvision_http_requests_total{method="GET",route="/health",status="200"}' in body
    assert "/metrics" not in api.app.openapi()["paths"]  # operational endpoint, not part of the public API schema


# ------------------------------------------------------------------------------------------------ CT bridge
def test_ct_bridge_emits_only_confirmed_drift_with_a_deterministic_event_id(lab, monkeypatch, tmp_path):
    monkeypatch.setenv("SOLARVISION_STATE_DIR", str(tmp_path / "state"))
    feed(lab, synthetic_rows(40, seed=30, classes=["a", "b"]))
    drift.run_once("classify", CFG, db_path=lab["db"], origin="test", now=lab["time"] + 1)
    assert ct_bridge.assess("classify", CFG, lab["db"], "test")["emit"] is False
    for offset in (10, 30):
        feed(lab, synthetic_rows(40, brightness=200, seed=int(offset), classes=["a", "b"]), offset=offset)
        drift.run_once("classify", CFG, db_path=lab["db"], origin="test", now=lab["time"] + offset + 5)
    decision = ct_bridge.assess("classify", CFG, lab["db"], "test")
    assert decision["emit"] and decision["payload"]["source"] == "monitoring" and decision["payload"]["labeled_samples"] == 0
    assert decision["event_id"] == ct_bridge.assess("classify", CFG, lab["db"], "test")["event_id"]  # same window => same event
    from src.orchestration import ct

    policy = ct.load_policy()
    first = ct.submit_event("drift_signal", decision["model"], "full", decision["event_id"], decision["reason"], decision["payload"], source="monitoring", policy=policy)
    again = ct.submit_event("drift_signal", decision["model"], "full", decision["event_id"], decision["reason"], decision["payload"], source="monitoring", policy=policy)
    assert (first["status"], again["status"]) == ("accepted", "duplicate")
    gate = ct.check_gates({"trigger": "drift_signal", "model": "resnet18", "profile": "full", "payload": decision["payload"], "synthetic": False}, "fp", "k", policy)
    assert gate["outcome"] == "drift_without_labels"  # unlabelled drift never starts a supervised training


# ---------------------------------------------------------------------------------- exporter, rules, dashboards
def test_exporter_reports_unreadable_sources_instead_of_inventing_values(tmp_path, monkeypatch):
    from prometheus_client import generate_latest

    from src.monitoring import exporter
    from src.orchestration import ct

    monkeypatch.setenv("SOLARVISION_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("SOLARVISION_DEPLOY_DIR", str(tmp_path / "deploy"))
    monkeypatch.setattr(exporter.status, "API_URL", "http://127.0.0.1:9/api")  # nothing listens here
    ct.submit_event("manual", "resnet18", "smoke", event_id="e1", scope="test")
    ct.submit_event("manual", "resnet18", "smoke", event_id="e2")
    text = generate_latest(exporter.make_registry()).decode()
    assert 'solarvision_exporter_source_up{source="prefect"} 0.0' in text and "solarvision_prefect_flow_runs{" not in text
    assert 'solarvision_ct_events_total{outcome="none",scope="test",status="received",trigger="manual"} 1.0' in text
    assert 'scope="real"' in text


def test_alert_rules_are_complete_conservative_and_unit_valid():
    document = yaml.safe_load((ROOT / "monitoring/prometheus/rules/solarvision.rules.yml").read_text(encoding="utf-8"))
    rules = {rule["alert"]: rule for group in document["groups"] for rule in group["rules"]}
    required = {"SolarVisionApiDown", "SolarVisionHighErrorRate", "SolarVisionHighLatencyP95", "SolarVisionHostCpuHigh", "SolarVisionHostMemoryHigh", "SolarVisionInferenceFailures",
                "SolarVisionDataDriftConfirmed", "SolarVisionPredictionDriftConfirmed", "SolarVisionModelQualityDegraded", "SolarVisionCtPipelineFailure"}
    assert required <= set(rules)
    for name, rule in rules.items():
        assert rule["for"] not in ("0s", "0m") and rule["labels"]["severity"] in ("warning", "critical"), name  # anti-noise: always a pending period
        assert rule["annotations"]["summary"] and rule["annotations"]["description"], name
    assert 'scope="real"' in rules["SolarVisionCtPipelineFailure"]["expr"]  # test CT events never raise the production alert
    routing = yaml.safe_load((ROOT / "monitoring/alertmanager/alertmanager.yml").read_text(encoding="utf-8"))
    assert routing["route"]["repeat_interval"] == "4h" and routing["route"]["routes"][0]["receiver"] == "sink-test" and routing["inhibit_rules"]


def test_grafana_dashboards_query_the_provisioned_prometheus_only():
    boards = {path.name: json.loads(path.read_text(encoding="utf-8")) for path in (ROOT / "monitoring/grafana/dashboards").glob("*.json")}
    assert set(boards) == {"system-api.json", "model-monitoring.json", "mlops-pipeline.json"}
    for name, board in boards.items():
        assert board["uid"].startswith("sv-") and board["panels"], name
        for panel in board["panels"]:
            assert panel["datasource"]["uid"] == "solarvision-prom" and panel["targets"], (name, panel["title"])
            assert all("expr" in target and "testdata" not in json.dumps(target).lower() for target in panel["targets"])
    exprs = " ".join(t["expr"] for b in boards.values() for p in b["panels"] for t in p["targets"])
    for needed in ("histogram_quantile(0.99", "solarvision_inference_total", "solarvision_drift_state", "solarvision_ct_events_total", "solarvision_prefect_flow_runs", "solarvision_gpu_utilization_percent"):
        assert needed in exprs
    datasource = yaml.safe_load((ROOT / "monitoring/grafana/provisioning/datasources/prometheus.yml").read_text(encoding="utf-8"))
    assert datasource["datasources"][0]["uid"] == "solarvision-prom"


def test_references_exist_for_each_domain_with_separate_versions():
    seen = {}
    for domain in config.DOMAINS:
        reference = drift.load_reference(domain, ROOT / "monitoring/references")
        assert reference is not None and reference["domain"] == domain and reference["n_images"] >= 30, domain
        seen[domain] = reference["version"]
    assert len(set(seen.values())) == 3  # the three domains are never mixed


def test_monitoring_ml_reports_stopped_services_as_unavailable_not_as_healthy(monkeypatch):
    from fastapi.testclient import TestClient

    from src.api import main as api
    from src.api import monitoring_ml

    for variable in ("SOLARVISION_PROMETHEUS_URL", "SOLARVISION_ALERTMANAGER_URL", "SOLARVISION_GRAFANA_URL"):
        monkeypatch.setenv(variable, "http://127.0.0.1:9")  # discard port: nothing answers
    monitoring_ml._cache.update(at=0.0, value=None)
    body = TestClient(api.app).get("/monitoring/ml").json()
    assert {s["status"] for s in body["services"].values()} == {"unavailable"}
    assert body["alerts"]["status"] == "unavailable" and body["alerts"]["active"] == []
    assert all(entry["state"] == "unavailable_no_ground_truth" for entry in body["quality"].values())  # nothing measured => nothing shown
    assert {d["url"].rsplit("/", 1)[-1] for d in body["dashboards"]} == {"sv-system", "sv-model", "sv-pipeline"}
    monitoring_ml._cache.update(at=0.0, value=None)
