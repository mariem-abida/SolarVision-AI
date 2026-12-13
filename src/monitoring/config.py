"""Monitoring configuration (configs/monitoring.yaml) and well-known paths."""

import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "monitoring.yaml"
# Served task -> reference domain. The three domains have different image distributions and are never mixed.
DOMAINS = ("panels", "defects", "classify")
MODEL_OF = {"panels": "panel", "defects": "defect", "classify": "resnet18"}


def load(path=None):
    return yaml.safe_load(Path(path or os.getenv("SOLARVISION_MONITOR_CONFIG") or CONFIG_PATH).read_text(encoding="utf-8"))


def database_path():
    return Path(os.getenv("SOLARVISION_MONITOR_DB", str(ROOT / "data" / "monitoring.sqlite3")))


def references_dir():
    return Path(os.getenv("SOLARVISION_MONITOR_REFERENCES", str(ROOT / "monitoring" / "references")))
