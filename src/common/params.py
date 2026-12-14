"""Shared access to params.yaml with ``smoke`` and ``candidate`` profile overlays.

* ``SOLARVISION_PROFILE=full`` (default): historical scientific values and paths.
* ``smoke``: tiny data, 1 epoch, everything under ``.smoke/`` with its own MLflow store.
* ``candidate`` (+ ``SOLARVISION_CANDIDATE_ID``): deliberate retraining; every output goes under
  ``candidates/<id>/`` and the historical checkpoints are protected by ``assert_not_historical``.
``SOLARVISION_OVERRIDES`` (JSON) is deep-merged last, e.g. ``{"classification": {"epochs": 3}}``.
"""

import copy
import json
import os
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
PARAMS_FILE = ROOT / "params.yaml"
OVERLAY_KEYS = ("paths", "classification", "detection")
CANDIDATES_DIR = "candidates"
PROTECTED = (
    "models/classification/resnet18_best.pth",
    "models/classification/vit_tiny_best.pth",
    "runs/detect/runs/solarvision/panel_detection_full",
    "runs/solarvision/defect_detection_full-2",
    "runs/solarvision/defect_detection_full",
    "runs/solarvision/defect_detection_pilot",
    "models/onnx",
)


def profile():
    return os.environ.get("SOLARVISION_PROFILE", "full").strip().lower() or "full"


def validate_candidate_id(value):
    value = (value or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", value):
        raise ValueError(
            "SOLARVISION_CANDIDATE_ID must match [A-Za-z0-9][A-Za-z0-9._-]{0,63}"
        )
    return value


def candidate_id():
    return validate_candidate_id(os.environ.get("SOLARVISION_CANDIDATE_ID", ""))


def _merge(base, extra):
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def assert_not_historical(path):
    """Raise if ``path`` is, or lies inside, a protected historical artifact location."""
    resolved = Path(path).resolve()
    for protected in PROTECTED:
        target = (ROOT / protected).resolve()
        if (
            resolved == target
            or target in resolved.parents
            or resolved in target.parents
        ):
            raise PermissionError(
                f"{path} would overwrite the historical artifact {protected}"
            )


def _candidate_overlay(cid):
    base = f"{CANDIDATES_DIR}/{cid}"
    return {
        "paths": {
            "classification_models": f"{base}/models/classification",
            "onnx_dir": f"{base}/models/onnx",
            "classification_reports": f"{base}/reports/classification",
            "detection_reports": f"{base}/reports/detection",
        },
        "detection": {
            "panel": {
                "project": f"{base}/runs",
                "name": "panel",
                "exist_ok": False,
                "best": f"{base}/runs/panel/weights/best.pt",
            },
            "defect": {
                "project": f"{base}/runs",
                "name": "defect",
                "exist_ok": False,
                "best": f"{base}/runs/defect/weights/best.pt",
            },
        },
    }


def load(name=None, params_file=PARAMS_FILE):
    name = name or profile()
    with open(params_file, encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if name == "full":
        merged = data
    elif name == "smoke":
        merged = copy.deepcopy(data)
        smoke = data.get("smoke", {})
        for key in OVERLAY_KEYS:
            if key in smoke:
                _merge(merged.setdefault(key, {}), copy.deepcopy(smoke[key]))
    elif name == "candidate":
        merged = _merge(copy.deepcopy(data), _candidate_overlay(candidate_id()))
    else:
        raise ValueError(f"Unknown SOLARVISION_PROFILE: {name!r}")
    overrides = os.environ.get("SOLARVISION_OVERRIDES")
    if overrides:
        _merge(merged, json.loads(overrides))
    if name == "candidate":
        for path in (
            merged["paths"]["classification_models"],
            merged["paths"]["onnx_dir"],
            merged["detection"]["panel"]["best"],
            merged["detection"]["defect"]["best"],
            merged["detection"]["panel"]["project"],
            merged["detection"]["defect"]["project"],
        ):
            assert_not_historical(path)
    return merged
