"""Glue between the API request path and monitoring. Never raises: monitoring must not break an inference."""

import logging
import os

from src.inference import serving
from src.monitoring import features, metrics, store

logger = logging.getLogger(__name__)
FAILURE_CATEGORY = {"unavailable": "model_unavailable", "HTTPException": "request_error"}


def origin():
    return os.getenv("SOLARVISION_MONITOR_ORIGIN", "production")


def enabled():
    return os.getenv("SOLARVISION_MONITOR", "on").strip().lower() != "off"


def _identity(task):
    info = serving.describe()["models"].get(metrics.SERVED_KEY[task], {})
    return {"model_id": metrics.MODEL_LABEL[task], "model_name": info.get("model"), "model_version": str(info.get("version") or "unknown"), "model_md5": info.get("md5")}


def success(task, prediction, preview, width, height, request_seconds):
    confidences = [d.confidence for d in prediction.detections or []]
    metrics.observe_prediction(task, status="ok", seconds_total=request_seconds, inference_seconds=(prediction.inference_ms or 0) / 1000,
                               confidence=prediction.confidence, predicted_class=prediction.predicted_class, confidences=confidences, n_detections=prediction.count)
    if not enabled():
        return
    try:
        described = features.describe_bytes(preview, width, height)
        store.record(task, "ok", features=described, predicted_class=prediction.predicted_class, confidence=prediction.confidence,
                     detections=[d.model_dump() for d in prediction.detections] if prediction.detections is not None else None,
                     inference_ms=prediction.inference_ms, request_ms=request_seconds * 1000, inspection_id=prediction.inspection_id, origin=origin(), **_identity(task))
    except Exception:  # noqa: BLE001
        metrics.MONITOR_ERRORS.inc()
        logger.exception("Could not write the prediction log")


def failure(task, error, request_seconds, category=None):
    category = category or FAILURE_CATEGORY.get(type(error).__name__) or "inference_error"
    metrics.observe_prediction(task, status="error", seconds_total=request_seconds, error_type=category)
    if not enabled():
        return
    try:
        store.record(task, "error", error_type=category, request_ms=request_seconds * 1000, origin=origin(), **_identity(task))
    except Exception:  # noqa: BLE001
        metrics.MONITOR_ERRORS.inc()
        logger.exception("Could not write the failure log")
