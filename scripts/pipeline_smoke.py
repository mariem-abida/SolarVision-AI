"""Run the whole pipeline wiring on tiny data (SOLARVISION_PROFILE=smoke), isolated in .smoke/.

Never touches real checkpoints, reports or mlflow.db. Not a scientific training run.
Usage: python scripts/pipeline_smoke.py [--skip-detection]
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STEPS = [
    ("smoke data", "src.data.make_smoke_data", False),
    ("train resnet18", "src.classification.train_resnet18", False),
    ("train vit", "src.classification.train_vit", False),
    ("eval resnet18", "src.classification.evaluate_resnet18", False),
    ("eval vit", "src.classification.evaluate_vit", False),
    ("train panel", "src.detection.train_panel_full", True),
    ("train defect", "src.detection.train_defect_full", True),
    ("eval panel", "src.detection.evaluate_panel", True),
    ("eval defect", "src.detection.evaluate_defect", True),
]


def _md5(path):
    return hashlib.md5(path.read_bytes()).hexdigest() if path.is_file() else None


def _check_smoke_tracking(skip_detection):
    """Smoke runs must exist in the isolated store, be tagged run_kind=smoke, and never in the real one."""
    import mlflow

    uri = "sqlite:///" + (ROOT / ".smoke" / "mlflow.db").as_posix()
    mlflow.set_tracking_uri(uri)
    runs = mlflow.search_runs(search_all_experiments=True, output_format="list")
    kinds = {r.data.tags.get("run_kind") for r in runs}
    expected = 2 if skip_detection else 4
    if len(runs) < expected or kinds != {"smoke"}:
        sys.exit(f"smoke tracking check failed: {len(runs)} runs, run_kind={kinds}")
    return len(runs)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-detection", action="store_true")
    args = parser.parse_args()
    env = {**os.environ, "SOLARVISION_PROFILE": "smoke", "PYTHONPATH": str(ROOT)}
    (ROOT / ".smoke").mkdir(exist_ok=True)
    real_db = ROOT / "mlflow.db"
    before = (
        _md5(real_db),
        sorted(p.name for p in (ROOT / "mlruns").glob("*"))
        if (ROOT / "mlruns").is_dir()
        else None,
    )
    for label, module, is_detection in STEPS:
        if is_detection and args.skip_detection:
            continue
        print(f"== {label}", flush=True)
        done = subprocess.run([sys.executable, "-m", module], cwd=ROOT, env=env)
        if done.returncode:
            sys.exit(f"smoke step failed: {label}")
    expected = [
        ".smoke/models/classification/resnet18_best.pth",
        ".smoke/models/classification/vit_tiny_best.pth",
        ".smoke/reports/classification/resnet18/test_metrics.json",
        ".smoke/reports/classification/vit_tiny/test_metrics.json",
    ]
    if not args.skip_detection:
        expected += [
            ".smoke/runs/panel/weights/best.pt",
            ".smoke/runs/defect/weights/best.pt",
            ".smoke/reports/detection/panel/test_metrics.json",
            ".smoke/reports/detection/defect/test_metrics.json",
        ]
    missing = [p for p in expected if not (ROOT / p).is_file()]
    if missing:
        sys.exit(f"smoke outputs missing: {missing}")
    runs = _check_smoke_tracking(args.skip_detection)
    after = (
        _md5(real_db),
        sorted(p.name for p in (ROOT / "mlruns").glob("*"))
        if (ROOT / "mlruns").is_dir()
        else None,
    )
    if before != after:
        sys.exit("smoke modified the real MLflow store")
    print(
        json.dumps(
            {
                "smoke": "ok",
                "smoke_mlflow_runs": runs,
                "real_mlflow_untouched": True,
                "outputs": expected,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
