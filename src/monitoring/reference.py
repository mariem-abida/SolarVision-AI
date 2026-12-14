"""Build versioned drift references from held-out validation data of EACH domain (never mixed).

  python -m src.monitoring.reference build --domain classify|panels|defects|all [--no-predictions] [--max-images N]

* classify  : PVF-10 thermal panel crops   -> data/processed/pvf10_grouped/val/<class>/*
* panels    : panel detection images       -> data/interim/panel_detection/val/images
* defects   : defect detection images      -> data/interim/defect_detection/valid/images

Image descriptors follow the same path as in production (RGB, thumbnail 1600 px, then the bounded descriptor).
Model outputs (classes, confidences, boxes per image) are produced by the REAL served models on the same images, so the
prediction-drift reference reflects expected behaviour on held-out data. Quality baselines are copied from the recorded
evaluation reports (never recomputed or invented).
"""

import argparse
import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageOps

from src.monitoring import config, drift, features

ROOT = config.ROOT
SUFFIXES = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
SOURCES = {
    "classify": ("data/processed/pvf10_grouped/val", "data/processed/pvf10_grouped.dvc"),
    "panels": ("data/interim/panel_detection/val/images", "data/raw/panel_detection.dvc"),
    "defects": ("data/interim/defect_detection/valid/images", "data/raw/defect_detection.dvc"),
}
BASELINES = {
    "classify": ("reports/classification/resnet18/test_metrics.json", "macro_f1"),
    "panels": ("reports/detection/panel/test_metrics.json", "map50"),
    "defects": ("reports/detection/defect/test_metrics.json", "map50"),
}


def list_images(folder, limit, seed):
    found = sorted(p for p in Path(folder).rglob("*") if p.suffix.lower() in SUFFIXES and p.is_file())
    random.Random(seed).shuffle(found)
    return sorted(found[:limit])


def describe_file(path):
    with Image.open(path) as raw:
        image = ImageOps.exif_transpose(raw).convert("RGB")
    width, height = image.size
    image.thumbnail((1600, 1600))
    return features.describe(image, width, height)


def baseline(domain):
    relative, metric = BASELINES[domain]
    try:
        value = json.loads((ROOT / relative).read_text(encoding="utf-8"))[metric]
    except (OSError, KeyError, ValueError):
        return None
    return {"metric": metric, "value": round(float(value), 4), "source": relative}


def predictions_for(domain, images):
    from src.inference.pipeline import SolarVisionPipeline

    pipeline = SolarVisionPipeline()
    rows = []
    for path in images:
        if domain == "classify":
            result = pipeline.classify_panel(str(path))
            rows.append({"predicted_class": result["predicted_class"], "confidence": result["confidence"], "detections": None})
        else:
            found = (pipeline.detect_panels if domain == "panels" else pipeline.detect_defects)(str(path))
            rows.append({"predicted_class": None, "confidence": None, "detections": json.dumps(
                [{"class_id": d["class_id"], "confidence": d["confidence"], "bbox_xyxy": d["bbox_xyxy"]} for d in found])})
    return rows


def build(domain, max_images=None, with_predictions=True, seed=None):
    cfg = config.load()["reference"]
    folder, dvc_file = SOURCES[domain]
    images = list_images(ROOT / folder, max_images or cfg["max_images"], seed if seed is not None else cfg["seed"])
    if not images:
        raise SystemExit(f"no reference images under {folder}")
    rows = [describe_file(p) for p in images]
    source = {"split": folder, "dvc_descriptor": dvc_file, "n_images": len(images), "seed": cfg["seed"],
              "note": "pixel statistics of 8-bit images; not calibrated temperatures"}
    reference = drift.build_reference(domain, rows, predictions_for(domain, images) if with_predictions else None, source, baseline(domain))
    return reference, drift.save_reference(reference)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["build"])
    parser.add_argument("--domain", default="all", choices=[*config.DOMAINS, "all"])
    parser.add_argument("--max-images", type=int)
    parser.add_argument("--no-predictions", action="store_true")
    args = parser.parse_args(argv)
    for domain in (config.DOMAINS if args.domain == "all" else [args.domain]):
        reference, target = build(domain, args.max_images, not args.no_predictions)
        print(json.dumps({"domain": domain, "version": reference["version"], "n_images": reference["n_images"], "file": str(target.relative_to(ROOT)),
                          "prediction": bool(reference["prediction"]), "baseline": reference["quality_baseline"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
