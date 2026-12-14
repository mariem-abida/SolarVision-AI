"""Supervised detection-metric integration check (phase 10): real test images + their real YOLO annotations -> running API -> monitoring store
-> ground truth attached -> ``src.monitoring.quality.evaluate_model``. Uses an isolated monitoring DB (SOLARVISION_MONITOR_DB of the API process
under test, passed with --db) and a SUBSET of the test split: it validates the plumbing and gives an indicative value, it does not replace the
historical full-split evaluation (reports/detection/*/test_metrics.json)."""
import argparse
import json
import sys
from pathlib import Path

import httpx
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.monitoring import config as monitoring_config  # noqa: E402
from src.monitoring import quality, store  # noqa: E402

DOMAINS = {"panels": ("panel_detection", "predict/panels"), "defects": ("defect_detection", "predict/defects")}


def boxes_from_labels(label_file, width, height):
    boxes = []
    for line in label_file.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        cls, cx, cy, w, h = int(parts[0]), *map(float, parts[1:5])
        boxes.append({"class_id": cls, "bbox_xyxy": [(cx - w / 2) * width, (cy - h / 2) * height, (cx + w / 2) * width, (cy + h / 2) * height]})
    return boxes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--db", required=True, help="monitoring SQLite used by the API under test (must NOT be data/monitoring.sqlite3)")
    parser.add_argument("--limit", type=int, default=60)
    args = parser.parse_args()
    args.db = Path(args.db)
    if Path(args.db).resolve() == (ROOT / "data" / "monitoring.sqlite3").resolve():
        raise SystemExit("refusing to write ground truth into the real monitoring database")
    cfg = monitoring_config.load()
    cfg["quality"]["min_labeled"] = min(cfg["quality"]["min_labeled"], args.limit)
    report = {}
    for domain, (folder, endpoint) in DOMAINS.items():
        base = ROOT / "data" / "interim" / folder / "test"
        images = sorted((base / "images").glob("*"))[: args.limit]
        for image in images:
            with Image.open(image) as handle:
                width, height = handle.size
            response = httpx.post(f"{args.api}/{endpoint}", files={"file": (image.name, image.read_bytes(), "image/jpeg")}, timeout=120)
            response.raise_for_status()
            truth = {"boxes": boxes_from_labels(base / "labels" / (image.stem + ".txt"), width, height), "source": "yolo-test-annotations"}
            assert store.attach_ground_truth(response.json()["inspection_id"], truth, args.db), "prediction not found in the monitoring store"
        rows = store.rows_after(domain, 0, limit=args.limit * 5, path=args.db)
        rows = [r for r in rows if r.get("ground_truth")][-args.limit:]
        report[domain] = {"images": len(images), **quality.evaluate_model(domain, rows, cfg)}
        print(domain, json.dumps({k: report[domain][k] for k in ("images", "state", "n_labeled", "metrics")}), flush=True)
    return 0 if all(v["state"] in ("measured", "degraded") for v in report.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
