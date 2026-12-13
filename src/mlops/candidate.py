"""Candidate / smoke model runs, shared by scripts/retrain.py and the Prefect flows.

One ``Context`` describes where a run reads/writes for the ``candidate`` profile (scientific retraining under
``candidates/<id>/``) or the ``smoke`` profile (tiny wiring check under ``.smoke/``). Steps run the existing
training/evaluation modules in a subprocess with the profile environment, so no business logic is duplicated.
"""

import hashlib
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from src.common import params as P
from src.inference import serving

ROOT = Path(__file__).resolve().parents[2]

# model -> (train module, eval module, registered model, task, primary test metric, experiment)
MODELS = {
    "resnet18": ("src.classification.train_resnet18", "src.classification.evaluate_resnet18",
                 "SolarVision-ResNet18-PVF10", "classification", "test_macro_f1", "SolarVision-PVF10-Classification"),
    "vit": ("src.classification.train_vit", "src.classification.evaluate_vit",
            "SolarVision-ViT-Tiny-PVF10", "classification", "test_macro_f1", "SolarVision-PVF10-Classification"),
    "panel": ("src.detection.train_panel_full", "src.detection.evaluate_panel",
              "SolarVision-YOLO11n-Panel-Detection", "detection", "test_map50", "SolarVision-YOLO-Detection"),
    "defect": ("src.detection.train_defect_full", "src.detection.evaluate_defect",
               "SolarVision-YOLO11n-Defect-Detection", "detection", "test_map50", "SolarVision-YOLO-Detection"),
}
CKPT_NAMES = {"resnet18": "resnet18_best.pth", "vit": "vit_tiny_best.pth"}
REPORT_DIRS = {"resnet18": "resnet18", "vit": "vit_tiny", "panel": "panel", "defect": "defect"}


class StepError(RuntimeError):
    """A subprocess step failed; ``tail`` holds the end of its output."""

    def __init__(self, message, returncode=None, tail=""):
        super().__init__(message)
        self.returncode, self.tail = returncode, tail


@dataclass
class Context:
    model: str
    profile: str  # "candidate" | "smoke"
    run_id: str  # candidate id (candidate) or orchestration id (smoke)
    overrides: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.model not in MODELS:
            raise ValueError(f"unknown model {self.model!r}; choose from {sorted(MODELS)}")
        if self.profile not in ("candidate", "smoke"):
            raise ValueError("profile must be 'candidate' or 'smoke'")
        self.train_module, self.eval_module, self.registered_name, self.task, self.primary, self.experiment = MODELS[self.model]
        P.validate_candidate_id(self.run_id)  # also keeps smoke ids path-safe
        self.root = (ROOT / "candidates" / self.run_id) if self.profile == "candidate" else (ROOT / ".smoke")
        cfg = self.params()
        self.mlflow_uri = cfg["paths"]["mlflow_uri"]
        if self.task == "classification":
            self.checkpoint = ROOT / cfg["paths"]["classification_models"] / CKPT_NAMES[self.model]
            self.report = ROOT / cfg["paths"]["classification_reports"] / REPORT_DIRS[self.model] / "test_metrics.json"
            self.artifact_path = "checkpoints"
        else:
            self.checkpoint = Path(cfg["detection"][self.model]["best"])
            self.checkpoint = self.checkpoint if self.checkpoint.is_absolute() else ROOT / self.checkpoint
            self.report = ROOT / cfg["paths"]["detection_reports"] / REPORT_DIRS[self.model] / "test_metrics.json"
            self.artifact_path = "weights"
        for protected in (self.checkpoint, self.report):
            if self.profile == "candidate":
                P.assert_not_historical(protected)
        self.manifest = self.root / (f"manifest-{self.model}.json" if self.profile == "smoke" else "manifest.json")

    def env(self):
        profile = "candidate" if self.profile == "candidate" else "smoke"
        env = {**os.environ, "SOLARVISION_PROFILE": profile, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8",
               "SOLARVISION_ORCH_ID": self.run_id, "MLFLOW_DISABLE_AGENT_HINT": "1"}
        if self.profile == "candidate":
            env["SOLARVISION_CANDIDATE_ID"] = self.run_id
        if self.overrides:
            env["SOLARVISION_OVERRIDES"] = json.dumps(self.overrides)
        return env

    def params(self):
        saved = {k: os.environ.get(k) for k in ("SOLARVISION_PROFILE", "SOLARVISION_CANDIDATE_ID", "SOLARVISION_OVERRIDES")}
        try:
            os.environ.update({k: v for k, v in self.env().items() if k in saved})
            if not self.overrides:
                os.environ.pop("SOLARVISION_OVERRIDES", None)
            return P.load(self.profile)
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    @staticmethod
    def _rel(path):
        resolved = Path(path).resolve()
        return (
            resolved.relative_to(ROOT).as_posix()
            if ROOT in resolved.parents
            else resolved.as_posix()
        )

    @property
    def rel_checkpoint(self):
        return self._rel(self.checkpoint)

    @property
    def rel_report(self):
        return self._rel(self.report)


def file_md5(path):
    return serving.file_md5(path)


def historical_fingerprints():
    """md5 of the four historical checkpoints (served defaults + the ViT checkpoint)."""
    paths = dict(serving.DEFAULTS, vit="models/classification/vit_tiny_best.pth")
    return {key: file_md5(ROOT / rel) for key, rel in paths.items() if (ROOT / rel).is_file()}


def run_module(ctx, module, timeout=None):
    """Run ``python -m module`` under the context's profile; raise StepError on failure/timeout."""
    try:
        done = subprocess.run([sys.executable, "-m", module], cwd=ROOT, env=ctx.env(), capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise StepError(f"{module} timed out after {timeout}s", tail=str(error.stdout or "")[-1500:]) from error
    tail = (done.stdout + done.stderr)[-3000:]
    if done.returncode:
        raise StepError(f"{module} exited with {done.returncode}", done.returncode, tail)
    return tail


def train(ctx, timeout=None):
    """Train the candidate. Idempotent: an existing complete manifest means training already happened."""
    if ctx.manifest.is_file() and ctx.checkpoint.is_file():
        try:
            recorded = json.loads(ctx.manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            recorded = {}
        if (
            recorded.get("run_id_label") == ctx.run_id
            and recorded.get("checkpoint_md5") == file_md5(ctx.checkpoint)
        ):
            return {"status": "skipped_existing", "checkpoint": ctx.rel_checkpoint}
    before = historical_fingerprints()
    tail = run_module(ctx, ctx.train_module, timeout)
    if historical_fingerprints() != before:
        raise StepError("CRITICAL: a historical checkpoint changed during training")
    return {"status": "trained", "checkpoint": ctx.rel_checkpoint, "tail": tail[-400:]}


def evaluate(ctx, timeout=None):
    before = historical_fingerprints()
    run_module(ctx, ctx.eval_module, timeout)
    if historical_fingerprints() != before:
        raise StepError("CRITICAL: a historical checkpoint changed during evaluation")
    return json.loads(ctx.report.read_text(encoding="utf-8"))


def find_run(ctx):
    """The MLflow run created by this context's training (matched on the orchestration/candidate tag)."""
    import mlflow

    mlflow.set_tracking_uri(ctx.mlflow_uri)
    experiment = mlflow.get_experiment_by_name(ctx.experiment)
    if experiment is None:
        return None
    flt = f"tags.`orchestration.id` = '{ctx.run_id}'" if ctx.profile == "smoke" else f"tags.candidate_id = '{ctx.run_id}'"
    runs = mlflow.search_runs([experiment.experiment_id], flt, order_by=["attributes.start_time DESC"],
                              max_results=20, output_format="list")
    wanted = {"resnet18": "ResNet18", "vit": "ViT-Tiny", "panel": "panel", "defect": "defect"}[ctx.model]
    for run in runs:
        if wanted.lower() in (run.info.run_name or "").lower():
            return run.info.run_id
    return None


def write_manifest(ctx, run_id, metrics_origin="training"):
    """Versioned, self-describing manifest: independent integrity source for candidate checkpoints."""
    from src.common import tracking

    manifest = {
        "model": ctx.model, "profile": ctx.profile, "run_id_label": ctx.run_id, "mlflow_run_id": run_id,
        "checkpoint": ctx.rel_checkpoint, "checkpoint_md5": file_md5(ctx.checkpoint), "checkpoint_bytes": ctx.checkpoint.stat().st_size,
        "report": ctx.rel_report if ctx.report.is_file() else None,
        "report_md5": file_md5(ctx.report) if ctx.report.is_file() else None,
        "data_versions": tracking.data_version("data/processed/pvf10_grouped", "data/interim/panel_detection", "data/interim/defect_detection"),
        "params_sha256": hashlib.sha256(json.dumps(ctx.params(), sort_keys=True).encode()).hexdigest(),
        "git_commit": tracking._git("rev-parse", "HEAD"), "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "metrics_origin": metrics_origin, "format": 1,
    }
    ctx.manifest.parent.mkdir(parents=True, exist_ok=True)
    ctx.manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def register(ctx, run_id):
    """Register the candidate as a new version (no alias) in the context's own store."""
    from src.mlops import registry

    client = registry.client(ctx.mlflow_uri)
    code = registry.main(["--uri", ctx.mlflow_uri, "register-candidate", ctx.registered_name, "--run-id", run_id,
                          "--checkpoint", ctx.rel_checkpoint, "--report", ctx.rel_report, "--artifact-path", ctx.artifact_path])
    if code:
        raise StepError(f"registration refused for {ctx.registered_name} (see output)")
    versions = [v for v in registry.versions(client, ctx.registered_name) if v.run_id == run_id]
    return int(versions[-1].version)
