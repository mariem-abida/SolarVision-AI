"""MLflow setup and provenance for training scripts (full, smoke and candidate profiles)."""

import os
import subprocess
from pathlib import Path

import yaml

from src.common import params as _params

ROOT = Path(__file__).resolve().parents[2]
CLASSIFICATION_EXPERIMENT = "SolarVision-PVF10-Classification"
DETECTION_EXPERIMENT = "SolarVision-YOLO-Detection"


def run_kind():
    """historical-style training, deliberate candidate retraining, or a smoke wiring check."""
    return {"full": "training", "candidate": "candidate", "smoke": "smoke"}[
        _params.profile()
    ]


def run_name(base):
    prefix = {
        "training": "",
        "candidate": f"candidate-{_params.candidate_id() if _params.profile() == 'candidate' else ''}-",
        "smoke": "smoke-",
    }[run_kind()]
    return prefix + base


def setup(experiment_name):
    import mlflow

    paths = _params.load()["paths"]
    mlflow.set_tracking_uri(paths["mlflow_uri"])
    artifact_root = paths.get("mlflow_artifacts")
    if artifact_root and mlflow.get_experiment_by_name(experiment_name) is None:
        # Smoke profile only: its artifacts never land in the real ./mlruns.
        mlflow.create_experiment(
            experiment_name, artifact_location=Path(artifact_root).resolve().as_uri()
        )
    return mlflow.set_experiment(experiment_name)


def guard_output(path):
    """Refuse to overwrite an existing historical checkpoint from the 'full' profile."""
    path = Path(path)
    if (
        _params.profile() == "full"
        and path.exists()
        and os.environ.get("SOLARVISION_ALLOW_HISTORICAL_OVERWRITE") != "1"
    ):
        raise SystemExit(
            f"{path} already exists. Use `python scripts/retrain.py ... --confirm-retrain` (candidate profile) "
            "or set SOLARVISION_ALLOW_HISTORICAL_OVERWRITE=1 to overwrite it on purpose."
        )
    if _params.profile() == "candidate":
        _params.assert_not_historical(path)


def data_version(*relative_paths):
    """md5 recorded in dvc.lock for the given data paths (None when unknown)."""
    try:
        lock = yaml.safe_load((ROOT / "dvc.lock").read_text(encoding="utf-8"))["stages"]
    except (OSError, KeyError, yaml.YAMLError, TypeError):
        return {}
    wanted, found = set(relative_paths), {}
    for stage in lock.values():
        for item in list(stage.get("outs", [])) + list(stage.get("deps", [])):
            if item.get("path") in wanted and item.get("md5"):
                found.setdefault(item["path"], item["md5"])
    return found


def _git(*args):
    try:
        return (
            subprocess.run(
                ["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10
            ).stdout.strip()
            or None
        )
    except (OSError, subprocess.SubprocessError):
        return None


def provenance_tags(*data_paths, extra=None):
    tags = {
        "run_kind": run_kind(),
        "metrics_origin": "training" if run_kind() != "smoke" else "smoke",
        "profile": _params.profile(),
        "git.commit": _git("rev-parse", "HEAD"),
        "git.dirty": str(bool(_git("status", "--porcelain", "--untracked-files=no"))),
    }
    if _params.profile() == "candidate":
        tags["candidate_id"] = _params.candidate_id()
    if os.environ.get("SOLARVISION_ORCH_ID"):  # set by orchestrated runs; lets flows find their own MLflow run
        tags["orchestration.id"] = os.environ["SOLARVISION_ORCH_ID"]
    for path, md5 in data_version(*data_paths).items():
        tags[f"data.{path}.md5"] = md5
    tags.update(extra or {})
    return {key: value for key, value in tags.items() if value is not None}


def log_checkpoint_provenance(path):
    """Tag the active run with the md5 of a checkpoint it produced."""
    import hashlib

    import mlflow

    resolved = Path(path).resolve()
    digest = hashlib.md5(resolved.read_bytes()).hexdigest()
    shown = (
        resolved.relative_to(ROOT).as_posix()
        if ROOT in resolved.parents
        else resolved.as_posix()
    )
    mlflow.set_tags({"checkpoint.path": shown, "checkpoint.md5": digest})
    return digest


def configure_yolo_logging(base_name):
    """Point Ultralytics' built-in MLflow callback (params, per-epoch metrics, weights) at our store."""
    paths = _params.load()["paths"]
    os.environ["MLFLOW_TRACKING_URI"] = paths["mlflow_uri"]
    os.environ["MLFLOW_EXPERIMENT_NAME"] = DETECTION_EXPERIMENT
    os.environ["MLFLOW_RUN"] = run_name(base_name)
    setup(DETECTION_EXPERIMENT)
    return os.environ["MLFLOW_RUN"]


def finalize_yolo_run(base_name, best_path, data_dir, extra=None):
    import mlflow

    """Tag the Ultralytics-created run with provenance and checkpoint md5; returns its run id (or None)."""
    full_name = run_name(base_name)
    mlflow.set_tracking_uri(_params.load()["paths"]["mlflow_uri"])
    experiment = mlflow.get_experiment_by_name(DETECTION_EXPERIMENT)
    if experiment is None:
        return None
    runs = mlflow.search_runs(
        [experiment.experiment_id],
        filter_string=f"tags.mlflow.runName = '{full_name}'",
        order_by=["attributes.start_time DESC"],
        max_results=1,
        output_format="list",
    )
    if not runs:
        return None
    run_id = runs[0].info.run_id
    with mlflow.start_run(run_id=run_id):
        mlflow.set_tags(provenance_tags(data_dir, extra=extra))
        if Path(best_path).is_file():
            log_checkpoint_provenance(best_path)
    return run_id
