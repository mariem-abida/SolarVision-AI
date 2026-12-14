"""Controlled selection of the checkpoints served by FastAPI from the MLflow Model Registry.

Default API behaviour is unchanged (fixed historical paths). With SOLARVISION_MODEL_SOURCE=registry the
API resolves the ``champion`` alias of each served model and only activates a checkpoint after verifying
that the file exists and that its md5 equals the md5 recorded in the registry (and in dvc.lock when the
checkpoint is a DVC output). Any failed check raises, so the API refuses to start rather than serve an
unverified model.
"""

import hashlib
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVED = {
    "panel": "SolarVision-YOLO11n-Panel-Detection",
    "defect": "SolarVision-YOLO11n-Defect-Detection",
    "classifier": "SolarVision-ResNet18-PVF10",
}
DEFAULTS = {
    "panel": "runs/detect/runs/solarvision/panel_detection_full/weights/best.pt",
    "defect": "runs/solarvision/defect_detection_full-2/weights/best.pt",
    "classifier": "models/classification/resnet18_best.pth",
}


def file_md5(path):
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_md5_or_none(path):
    """Checkpoint identity when dvc.lock is not shipped (containers): hash of the mounted file itself, None when it is absent."""
    try:
        return file_md5(path)
    except OSError:
        return None


def lock_md5(relative):
    try:
        text = (ROOT / "dvc.lock").read_text(encoding="utf-8")
    except OSError:
        return None
    found = re.search(
        r"-\s*path:\s*"
        + re.escape(relative)
        + r"\s+hash:\s*md5\s+md5:\s*([a-f0-9]{32})",
        text,
    )
    return found.group(1) if found else None


def version_checkpoint(tags):
    """(relative path, expected md5) recorded on a model version's run/version tags."""
    path = tags.get("checkpoint.path") or tags.get("evidence.checkpoint")
    md5 = tags.get("checkpoint.md5") or tags.get("evidence.checkpoint_dvc_md5")
    return path, md5


def candidate_manifest_path(relative):
    parts = Path(relative).parts
    return ROOT / parts[0] / parts[1] / "manifest.json" if len(parts) > 2 else None


def verify_candidate_manifest(relative, actual_md5):
    """A candidate checkpoint must be described by candidates/<id>/manifest.json with the same md5."""
    import json

    manifest_path = candidate_manifest_path(relative)
    if manifest_path is None or not manifest_path.is_file():
        return [f"candidate manifest missing for {relative}"]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [f"candidate manifest unreadable: {manifest_path}"]
    problems = []
    if manifest.get("checkpoint") != relative:
        problems.append("candidate manifest checkpoint path differs")
    if manifest.get("checkpoint_md5") != actual_md5:
        problems.append("candidate manifest md5 differs from the checkpoint")
    return problems


def verify_checkpoint(relative, expected_md5):
    """Return the list of problems preventing activation of a checkpoint (empty means safe)."""
    problems = []
    if not relative or not expected_md5:
        return [
            "registry has no checkpoint path/md5 for this version (run sync-evidence or register-candidate)"
        ]
    path = (ROOT / relative).resolve()
    if ROOT.resolve() not in path.parents:
        return [f"checkpoint outside the project: {relative}"]
    if not path.is_file():
        return [f"checkpoint missing: {relative}"]
    actual = file_md5(path)
    if actual != expected_md5:
        problems.append(
            f"md5 mismatch for {relative}: file {actual} != registry {expected_md5}"
        )
    if relative.startswith("candidates/"):
        # Candidates have no dvc.lock entry: their own versioned manifest is the second, independent source.
        problems += verify_candidate_manifest(relative, actual)
    locked = lock_md5(relative)
    if locked and locked != actual:
        problems.append(f"md5 mismatch with dvc.lock for {relative}: {locked}")
    return problems


def resolve_champions(uri=None, alias="champion"):
    """Resolve and verify the registry's champion checkpoints; raise RuntimeError if any check fails."""
    from mlflow import MlflowClient

    uri = uri or os.getenv("SOLARVISION_MLFLOW_URI", "sqlite:///mlflow.db")
    client = MlflowClient(tracking_uri=uri, registry_uri=uri)
    paths, failures = {}, []
    for key, model in SERVED.items():
        try:
            version = client.get_model_version_by_alias(model, alias)
        except Exception as error:  # noqa: BLE001
            failures.append(f"{model}: no '{alias}' alias ({error})")
            continue
        run_tags = client.get_run(version.run_id).data.tags
        relative, md5 = version_checkpoint({**run_tags, **version.tags})
        problems = verify_checkpoint(relative, md5)
        if problems:
            failures.extend(f"{model} v{version.version}: {p}" for p in problems)
        else:
            paths[key] = {
                "path": ROOT / relative,
                "model": model,
                "version": str(version.version),
                "md5": md5,
            }
    if failures:
        raise RuntimeError("; ".join(failures))
    return paths


LAST_RESOLUTION = {}


def serving_paths():
    """Checkpoint paths for the API: None keeps the historical defaults."""
    LAST_RESOLUTION.clear()
    if os.getenv("SOLARVISION_MODEL_SOURCE", "local").strip().lower() != "registry":
        return None
    resolved = resolve_champions()
    LAST_RESOLUTION.update(
        {key: {k: v for k, v in value.items() if k != "path"} for key, value in resolved.items()}
    )
    return {key: value["path"] for key, value in resolved.items()}


def describe():
    """Identity of what is served: application version and, in registry mode, the verified champion versions/md5."""
    registry_mode = os.getenv("SOLARVISION_MODEL_SOURCE", "local").strip().lower() == "registry"
    return {
        "app_version": os.getenv("SOLARVISION_APP_VERSION", "unknown"),
        "git_sha": os.getenv("SOLARVISION_GIT_SHA", "unknown"),
        "environment": os.getenv("SOLARVISION_ENVIRONMENT", "unknown"),
        "model_source": "registry" if registry_mode else "local",
        # Local mode: the historical checkpoints, identified by their dvc.lock md5 (None when the file is not tracked here).
        "models": dict(LAST_RESOLUTION) if registry_mode else {
            k: {"path": v, "version": "historical", "md5": lock_md5(v) or _file_md5_or_none(ROOT / v)} for k, v in DEFAULTS.items()},
    }
