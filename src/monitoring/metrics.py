"""Prometheus instrumentation of the API process (dedicated registry, bounded label cardinality).

Labels are limited to: HTTP method, route TEMPLATE (never the raw URL), status code, task/model names, predicted class
(<= 10 PVF-10 classes + panel/defect), drift domain/kind/state. Inspection ids, file names and user ids never appear.

Resource metrics are kept apart by scope: ``solarvision_process_*`` (this API process), ``solarvision_container_*`` (cgroup
of the container, only when read from a Linux container), ``solarvision_host_*`` (machine/VM seen by the process) and
``solarvision_gpu_*`` (NVML, only when a GPU is really readable). Cluster-level facts (``up``, pod discovery) come from
Prometheus itself, not from the application.
"""

import os
import time
from pathlib import Path

import psutil
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.exposition import CONTENT_TYPE_LATEST

REGISTRY = CollectorRegistry(auto_describe=True)
MODEL_LABEL = {"classify": "resnet18", "panels": "yolo11n-panel", "defects": "yolo11n-defect"}
SERVED_KEY = {"classify": "classifier", "panels": "panel", "defects": "defect"}
LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30)
CONFIDENCE_BUCKETS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99, 1.0)
STARTED = time.time()

HTTP_REQUESTS = Counter("solarvision_http_requests_total", "HTTP requests by method, route template and status code", ["method", "route", "status"], registry=REGISTRY)
HTTP_DURATION = Histogram("solarvision_http_request_duration_seconds", "HTTP request duration by route template", ["method", "route"], buckets=LATENCY_BUCKETS, registry=REGISTRY)
INFERENCES = Counter("solarvision_inference_total", "Prediction requests by task, model and outcome", ["task", "model", "status"], registry=REGISTRY)
INFERENCE_FAILURES = Counter("solarvision_inference_failures_total", "Failed predictions by task, model and failure category", ["task", "model", "error_type"], registry=REGISTRY)
INFERENCE_DURATION = Histogram("solarvision_inference_duration_seconds", "Model compute time per prediction", ["task", "model"], buckets=LATENCY_BUCKETS, registry=REGISTRY)
PREDICTION_DURATION = Histogram("solarvision_prediction_request_duration_seconds", "End-to-end prediction handling time (decode + inference + persistence)", ["task"], buckets=LATENCY_BUCKETS, registry=REGISTRY)
CONFIDENCE = Histogram("solarvision_prediction_confidence", "Confidence of predictions (top-1 class or each detection) - NOT an accuracy", ["task", "model"], buckets=CONFIDENCE_BUCKETS, registry=REGISTRY)
PREDICTED_CLASS = Counter("solarvision_predicted_class_total", "Predicted class counts (classification only)", ["task", "predicted_class"], registry=REGISTRY)
DETECTIONS = Histogram("solarvision_detections_per_image", "Number of detections per image", ["task", "model"], buckets=(0, 1, 2, 3, 5, 8, 13, 21, 34, 55), registry=REGISTRY)
MODEL_INFO = Gauge("solarvision_model_info", "Model actually served (value 1); version/md5 identify the checkpoint", ["task", "model", "version", "md5", "source"], registry=REGISTRY)
MODEL_LOADED = Gauge("solarvision_model_loaded", "1 when the model object is usable for inference", ["task", "model"], registry=REGISTRY)
API_READY = Gauge("solarvision_api_ready", "1 when every served model is loaded (same contract as GET /ready)", registry=REGISTRY)
MONITOR_ERRORS = Counter("solarvision_monitoring_write_errors_total", "Prediction-log writes that failed (inference is never blocked)", registry=REGISTRY)
DRIFT_STATE = Gauge("solarvision_drift_state", "Drift state set (1 for the current state): insufficient_data|no_drift|drift_suspected|drift_confirmed|reference_missing", ["domain", "kind", "state"], registry=REGISTRY)
DRIFT_SAMPLES = Gauge("solarvision_drift_pending_samples", "New predictions waiting for the next drift window", ["domain", "kind"], registry=REGISTRY)
DRIFT_CONSECUTIVE = Gauge("solarvision_drift_consecutive_windows", "Consecutive drifted windows", ["domain", "kind"], registry=REGISTRY)
DRIFT_SHARE = Gauge("solarvision_drift_drifted_share", "Share of drifted descriptors/outputs in the last window", ["domain", "kind"], registry=REGISTRY)
DRIFT_SCORE = Gauge("solarvision_drift_psi", "PSI of one descriptor in the last window (reference = same-domain data)", ["domain", "kind", "feature"], registry=REGISTRY)
QUALITY_STATE = Gauge("solarvision_model_quality_state", "Supervised quality state set: unavailable_no_ground_truth|insufficient_labels|measured|degraded", ["model", "state"], registry=REGISTRY)
QUALITY = Gauge("solarvision_model_quality", "Supervised metric from real ground truth (absent when unavailable)", ["model", "metric"], registry=REGISTRY)
QUALITY_BASELINE = Gauge("solarvision_model_quality_baseline", "Recorded reference value of the headline metric", ["model", "metric"], registry=REGISTRY)
LABELED = Gauge("solarvision_ground_truth_samples", "Predictions that have a real ground-truth label", ["model"], registry=REGISTRY)
LAST_EVALUATION = Gauge("solarvision_monitoring_last_evaluation_timestamp_seconds", "Unix time of the last monitoring evaluation", registry=REGISTRY)

DRIFT_STATES = ("insufficient_data", "no_drift", "drift_suspected", "drift_confirmed", "reference_missing")
QUALITY_STATES = ("unavailable_no_ground_truth", "insufficient_labels", "measured", "degraded")


# ------------------------------------------------------------------------------------------- resource collectors
def _containerized():
    # Docker: /.dockerenv; Podman: /run/.containerenv; Kubernetes (cgroup v2 hides the cgroup path): service-account env; cgroup v1 names.
    if Path("/.dockerenv").exists() or Path("/run/.containerenv").exists() or os.getenv("KUBERNETES_SERVICE_HOST"):
        return True
    try:
        return any(k in Path("/proc/1/cgroup").read_text() for k in ("docker", "kubepods", "containerd"))
    except OSError:
        return False


def _read_number(path):
    try:
        text = Path(path).read_text().strip()
        return None if text in ("max", "") else float(text)
    except (OSError, ValueError):
        return None


def _cgroup():
    """(memory_bytes, memory_limit_bytes, cpu_seconds) of the container cgroup (v2 then v1), None entries when unreadable."""
    memory = _read_number("/sys/fs/cgroup/memory.current") or _read_number("/sys/fs/cgroup/memory/memory.usage_in_bytes")
    limit = _read_number("/sys/fs/cgroup/memory.max") or _read_number("/sys/fs/cgroup/memory/memory.limit_in_bytes")
    cpu = None
    try:
        for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines():
            if line.startswith("usage_usec"):
                cpu = float(line.split()[1]) / 1e6
    except OSError:
        usage = _read_number("/sys/fs/cgroup/cpuacct/cpuacct.usage")
        cpu = None if usage is None else usage / 1e9
    return memory, limit, cpu


class _Nvml:
    """NVML handle; ``available`` is False (and no GPU series is exposed) when no NVIDIA driver/GPU is readable."""

    def __init__(self):
        self.available, self.handles = False, []
        if os.getenv("SOLARVISION_DISABLE_GPU_METRICS") == "1":
            return
        try:
            import pynvml

            pynvml.nvmlInit()
            self.pynvml = pynvml
            self.handles = [(i, pynvml.nvmlDeviceGetHandleByIndex(i)) for i in range(pynvml.nvmlDeviceGetCount())]
            self.available = bool(self.handles)
        except Exception:  # noqa: BLE001 - missing library, no driver, no GPU
            self.available = False


class ResourceCollector:
    def __init__(self):
        self.process = psutil.Process()
        self.process.cpu_percent(None)  # prime: the first reading is meaningless
        psutil.cpu_percent(None)
        self.nvml = _Nvml()
        self.containerized = _containerized()

    def collect(self):
        def gauge(name, doc, value, labels=None, label_names=()):
            family = GaugeMetricFamily(name, doc, labels=label_names)
            family.add_metric(labels or [], value)
            return family

        with self.process.oneshot():
            yield gauge("solarvision_process_cpu_percent", "CPU of this API process since the previous scrape (100 = one core)", self.process.cpu_percent(None))
            yield gauge("solarvision_process_resident_memory_bytes", "Resident memory of this API process", self.process.memory_info().rss)
            yield gauge("solarvision_process_threads", "Threads of this API process", self.process.num_threads())
        yield gauge("solarvision_process_uptime_seconds", "Seconds since this API process started", time.time() - STARTED)
        memory = psutil.virtual_memory()
        yield gauge("solarvision_host_cpu_percent", "CPU utilisation of the machine/VM seen by the process (all cores = 100)", psutil.cpu_percent(None))
        yield gauge("solarvision_host_memory_used_bytes", "Memory used on the machine/VM seen by the process", memory.total - memory.available)
        yield gauge("solarvision_host_memory_total_bytes", "Total memory of the machine/VM seen by the process", memory.total)
        yield gauge("solarvision_host_memory_percent", "Memory utilisation of the machine/VM seen by the process", memory.percent)
        yield gauge("solarvision_runtime_container", "1 when this API runs inside a container (host_* then describe the container's VM)", 1 if self.containerized else 0)
        if self.containerized:
            used, limit, cpu = _cgroup()
            if used is not None:
                yield gauge("solarvision_container_memory_bytes", "Container cgroup memory usage", used)
            if limit is not None and limit < memory.total * 2:
                yield gauge("solarvision_container_memory_limit_bytes", "Container cgroup memory limit", limit)
            if cpu is not None:
                family = GaugeMetricFamily("solarvision_container_cpu_seconds", "Container cgroup cumulative CPU seconds (use rate())")
                family.add_metric([], cpu)
                yield family
        yield gauge("solarvision_gpu_available", "1 when an NVIDIA GPU is readable through NVML; no gpu series exist otherwise", 1 if self.nvml.available else 0)
        if self.nvml.available:
            names = ("gpu",)
            util, used_m, total_m, temp = (GaugeMetricFamily(n, d, labels=names) for n, d in (
                ("solarvision_gpu_utilization_percent", "GPU utilisation"), ("solarvision_gpu_memory_used_bytes", "GPU memory used"),
                ("solarvision_gpu_memory_total_bytes", "GPU memory total"), ("solarvision_gpu_temperature_celsius", "GPU temperature")))
            for index, handle in self.nvml.handles:
                try:
                    rates = self.nvml.pynvml.nvmlDeviceGetUtilizationRates(handle)
                    mem = self.nvml.pynvml.nvmlDeviceGetMemoryInfo(handle)
                    util.add_metric([str(index)], rates.gpu)
                    used_m.add_metric([str(index)], mem.used)
                    total_m.add_metric([str(index)], mem.total)
                    temp.add_metric([str(index)], self.nvml.pynvml.nvmlDeviceGetTemperature(handle, 0))
                except Exception:  # noqa: BLE001 - a flaky reading is skipped, never invented
                    continue
            yield from (util, used_m, total_m, temp)


REGISTRY.register(ResourceCollector())


# --------------------------------------------------------------------------------------------------- recording
def observe_http(method, route, status, seconds):
    HTTP_REQUESTS.labels(method, route, str(status)).inc()
    HTTP_DURATION.labels(method, route).observe(seconds)


def observe_prediction(task, *, status, seconds_total, inference_seconds=None, confidence=None, predicted_class=None, confidences=(), n_detections=None, error_type=None):
    model = MODEL_LABEL.get(task, task)
    INFERENCES.labels(task, model, status).inc()
    PREDICTION_DURATION.labels(task).observe(seconds_total)
    if status == "ok":
        if inference_seconds is not None:
            INFERENCE_DURATION.labels(task, model).observe(inference_seconds)
        for value in ([confidence] if confidence is not None else []) + list(confidences):
            CONFIDENCE.labels(task, model).observe(value)
        if predicted_class is not None:
            PREDICTED_CLASS.labels(task, predicted_class).inc()
        if n_detections is not None:
            DETECTIONS.labels(task, model).observe(n_detections)
    else:
        INFERENCE_FAILURES.labels(task, model, error_type or "unknown").inc()


def set_models(describe, availability):
    """Publish the identity of the served models and whether each one is usable."""
    MODEL_INFO.clear()
    served = describe.get("models", {})
    for task, key in SERVED_KEY.items():
        info = served.get(key, {})
        MODEL_INFO.labels(task, MODEL_LABEL[task], str(info.get("version") or "unknown"), str(info.get("md5") or "unknown"), describe.get("model_source", "unknown")).set(1)
        MODEL_LOADED.labels(task, MODEL_LABEL[task]).set(1 if availability.get(task) else 0)
    API_READY.set(1 if availability and all(availability.values()) else 0)


def publish_drift(domain, kind, status):
    for state in DRIFT_STATES:
        DRIFT_STATE.labels(domain, kind, state).set(1 if status["state"] == state else 0)
    DRIFT_SAMPLES.labels(domain, kind).set(status.get("pending", 0))
    DRIFT_CONSECUTIVE.labels(domain, kind).set(status.get("consecutive", 0))
    last = status.get("last_window")
    if last and last.get("drifted_share") is not None:
        DRIFT_SHARE.labels(domain, kind).set(last["drifted_share"])


def publish_scores(domain, kind, details):
    for name, value in (details or {}).get("features", {}).items():
        if "psi" in value:
            DRIFT_SCORE.labels(domain, kind, name).set(value["psi"])


def publish_quality(model, result):
    for state in QUALITY_STATES:
        QUALITY_STATE.labels(model, state).set(1 if result["state"] == state else 0)
    LABELED.labels(model).set(result.get("n_labeled", 0))
    for metric in ("accuracy", "macro_precision", "macro_recall", "macro_f1", "map50", "map50_95"):
        try:
            QUALITY.remove(model, metric)
        except KeyError:
            pass
    for metric, value in ((result.get("metrics") or {}).items()):
        if metric in ("accuracy", "macro_precision", "macro_recall", "macro_f1", "map50", "map50_95"):
            QUALITY.labels(model, metric).set(value)  # only measured values are exposed
    baseline = result.get("baseline")
    if baseline:
        QUALITY_BASELINE.labels(model, baseline["metric"]).set(baseline["value"])


def render():
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
