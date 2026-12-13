"""SolarVision Prefect flows: data preparation, training, evaluation/registration and the end-to-end pipeline.

The tasks only orchestrate: DVC stages, src.mlops.candidate (the logic behind scripts/retrain.py) and
src.mlops.registry do the real work. Retries apply to transient errors only (never to a training run);
permanent errors stop dependent steps; every step is idempotent so re-running a flow resumes it.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml
from prefect import flow, get_run_logger, task
from prefect.artifacts import create_markdown_artifact, create_table_artifact
from prefect.runtime import flow_run

from src.mlops import candidate
from src.orchestration.core import (
    PermanentError,
    TransientError,
    exclusive,
    log_event,
    maybe_fail,
    retry_only_transient,
    retry_settings,
)

ROOT = Path(__file__).resolve().parents[2]
DATA_STAGES = ["clean_yolo", "extract_pvf10", "prepare_pvf10", "prepare_pvf10_grouped"]
TRANSIENT_MARKERS = ("Unable to acquire lock", "database is locked", "Connection refused", "Max retries exceeded", "timed out")
RETRIES, RETRY_DELAYS = retry_settings()
TRAIN_TIMEOUT = float(os.getenv("SOLARVISION_TRAIN_TIMEOUT", 6 * 3600))
STEP_TIMEOUT = float(os.getenv("SOLARVISION_STEP_TIMEOUT", 1800))

retrying = {"retries": RETRIES, "retry_delay_seconds": RETRY_DELAYS, "retry_condition_fn": retry_only_transient}


def _logger():
    return get_run_logger()


def _owner():
    return flow_run.id or f"local-{os.getpid()}"


def _classify(error):
    """Map a failed step to the right error class based on its output."""
    text = f"{error} {getattr(error, 'tail', '')}"
    if any(marker.lower() in text.lower() for marker in TRANSIENT_MARKERS):
        return TransientError(str(error))
    return error


def _dvc(*args):
    exe = Path(sys.executable).parent / ("dvc.exe" if os.name == "nt" else "dvc")
    done = subprocess.run([str(exe), *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=STEP_TIMEOUT)
    if done.returncode and "Unable to acquire lock" in done.stderr:
        raise TransientError("DVC repository is locked by another process")
    return done


# ------------------------------------------------------------------------------------------ data tasks
@task(name="check-raw-sources", **retrying)
def check_sources():
    maybe_fail("check_sources")
    found = {}
    for descriptor in sorted((ROOT / "data").rglob("*.dvc")):
        text = descriptor.read_text(encoding="utf-8")
        md5 = re.search(r"md5:\s*([0-9a-f]{32}(?:\.dir)?)", text)
        target = descriptor.with_suffix("")
        if not md5 or not target.exists():
            raise PermanentError(f"raw dataset missing or undescribed: {descriptor.relative_to(ROOT)}")
        found[target.relative_to(ROOT).as_posix()] = md5.group(1)
    if not found:
        raise PermanentError("no DVC-tracked raw datasets found")
    return found


@task(name="dvc-status", **retrying)
def dvc_status():
    """Changed stages according to DVC (empty dict = everything up to date). Raw data are verified too."""
    maybe_fail("dvc_status")
    done = _dvc("status", "--json")
    if done.returncode:
        raise PermanentError(f"dvc status failed: {done.stderr[-400:]}")
    return json.loads(done.stdout or "{}")


def _data_drift(entries):
    """Changed outputs, or changed dependencies under data/ (as opposed to code-only changes)."""
    drift = []
    for entry in entries:
        for item in entry if isinstance(entry, list) else [entry]:
            for kind, files in item.items():
                for path in files if isinstance(files, dict) else {}:
                    normalized = path.replace("\\", "/")
                    if kind == "changed outs" or normalized.startswith("data/"):
                        drift.append(normalized)
    return drift


@task(name="ensure-dvc-stage", **retrying)
def ensure_stage(stage, status, mode):
    """verify: the stage must be up to date; repro: run `dvc repro -s` (a no-op when up to date)."""
    maybe_fail(f"stage:{stage}")
    entries = [v for key, v in status.items() if key == stage or key.startswith(stage + ":")]
    if not entries:
        return {"stage": stage, "state": "up_to_date"}
    drift = _data_drift(entries)
    if mode == "verify":
        if drift:
            raise PermanentError(f"DVC stage '{stage}' has data drift ({drift}); run the full data preparation flow (explicit confirmation)")
        # Only pipeline code changed since dvc.lock was written: data are intact, report it without failing.
        return {"stage": stage, "state": "code_changed_data_intact"}
    done = _dvc("repro", "-s", stage)
    if done.returncode:
        err = TransientError if "Unable to acquire lock" in done.stderr else PermanentError
        raise err(f"dvc repro {stage} failed: {done.stderr[-400:]}")
    return {"stage": stage, "state": "reproduced"}


@task(name="data-quality-checks", **retrying)
def data_quality():
    maybe_fail("data_quality")
    from src.data.prepare_pvf10_grouped import get_group

    base = ROOT / "data/processed/pvf10_grouped"
    report, groups = {}, {}
    for split in ("train", "val", "test"):
        files = [f for f in (base / split).rglob("*") if f.is_file()]
        classes = {f.parent.name for f in files}
        if not files or len(classes) != 10:
            raise PermanentError(f"PVF-10 split '{split}' invalid: {len(files)} images, {len(classes)} classes")
        groups[split] = {get_group(f) for f in files}
        report[split] = len(files)
    for a, b in (("train", "val"), ("train", "test"), ("val", "test")):
        if groups[a] & groups[b]:
            raise PermanentError(f"group leakage between {a} and {b}: {len(groups[a] & groups[b])} groups")
    yolo = {}
    for name, val in (("panel_detection", "val"), ("defect_detection", "valid")):
        for split in ("train", val, "test"):
            images = list((ROOT / "data/interim" / name / split / "images").glob("*"))
            labels = list((ROOT / "data/interim" / name / split / "labels").glob("*.txt"))
            if not images or len(labels) < len(images):
                raise PermanentError(f"YOLO split {name}/{split}: {len(images)} images, {len(labels)} labels")
            yolo[f"{name}/{split}"] = len(images)
    return {"pvf10_grouped": report, "yolo": yolo, "leakage": 0}


@task(name="record-dvc-versions")
def record_versions():
    lock = yaml.safe_load((ROOT / "dvc.lock").read_text(encoding="utf-8"))["stages"]
    rows = []
    for stage in DATA_STAGES:
        for out in lock.get(stage, {}).get("outs", []):
            rows.append({"stage": stage, "path": out["path"], "md5": out.get("md5"), "nfiles": out.get("nfiles")})
    create_table_artifact(key="dvc-data-versions", table=rows, description="dvc.lock hashes of the data stages used by this run")
    return rows


@flow(name="solarvision-data-preparation", log_prints=False)
def data_preparation_flow(profile: str = "smoke", confirm_full: bool = False, lock_owner: str | None = None,
                          mode: str = "auto"):
    """Ingestion -> integrity -> extraction -> cleaning -> preprocessing -> grouping -> quality -> DVC versions.

    smoke: verification only (nothing is rebuilt). full: out-of-date stages are reproduced; requires confirm_full."""
    logger = _logger()
    if profile not in ("smoke", "full"):
        raise PermanentError("profile must be 'smoke' or 'full'")
    if profile == "full" and not confirm_full:
        raise PermanentError("full data preparation requires confirm_full=True")
    if mode == "skip":  # CI without private data: the smoke profile only needs its own synthetic data
        if profile != "smoke":
            raise PermanentError("data preparation can only be skipped for the smoke profile (synthetic data)")
        return {"sources": 0, "stages": [{"stage": stage, "state": "skipped"} for stage in DATA_STAGES], "quality": None, "versions": []}
    if mode == "auto":
        mode = "repro" if profile == "full" else "verify"
    if mode not in ("verify", "repro"):
        raise PermanentError("mode must be auto, verify, repro or skip")
    with exclusive("data-preparation", lock_owner or _owner()):
        sources = check_sources()
        log_event(logger, "sources_checked", datasets=len(sources))
        status = dvc_status()
        results = []
        for stage in DATA_STAGES:  # order = dependency order; a permanent error stops the rest
            results.append(ensure_stage(stage, status, mode))
        quality = data_quality()
        versions = record_versions()
        log_event(logger, "data_ready", profile=profile, stages=[r["state"] for r in results], quality=quality)
    return {"sources": len(sources), "stages": results, "quality": quality, "versions": versions}


# ------------------------------------------------------------------------------------ training tasks
def _context(model, profile, run_id, overrides):
    return candidate.Context(model, profile, run_id, overrides or {})


@task(name="validate-training-inputs", **retrying)
def validate_inputs(model, profile, run_id, overrides):
    maybe_fail("validate_inputs")
    ctx = _context(model, profile, run_id, overrides)
    cfg = ctx.params()
    if ctx.task == "classification":
        data = ROOT / cfg["paths"]["pvf10_grouped"]
        if not (data / "train").is_dir():
            raise PermanentError(f"training data missing: {data}")
    else:
        yaml_path = ROOT / cfg["detection"][model]["data"]
        if not yaml_path.is_file():
            raise PermanentError(f"dataset yaml missing: {yaml_path}")
    if ctx.profile == "candidate" and ctx.root.exists() and not ctx.manifest.is_file():
        raise PermanentError(f"{ctx.root} exists without manifest (interrupted run); choose a new candidate id or clean it")
    return {"data": "ok", "checkpoint": ctx.rel_checkpoint}


@task(name="prepare-smoke-data", **retrying)
def prepare_smoke_data(model, run_id, overrides):
    ctx = _context(model, "smoke", run_id, overrides)
    if os.getenv("SOLARVISION_SMOKE_DATA") == "provided" and (ROOT / ctx.params()["paths"]["pvf10_grouped"] / "train").is_dir():
        return "provided"  # CI: synthetic data written by scripts/make_ci_data.py, no private dataset to sample from
    try:
        candidate.run_module(ctx, "src.data.make_smoke_data", STEP_TIMEOUT)
    except candidate.StepError as error:
        raise _classify(error) from error
    return "ready"


@task(name="train-model", retries=0, timeout_seconds=TRAIN_TIMEOUT + 60)  # never auto-retry an expensive run
def train_model(model, profile, run_id, overrides):
    maybe_fail("train")
    ctx = _context(model, profile, run_id, overrides)
    try:
        return candidate.train(ctx, TRAIN_TIMEOUT)
    except candidate.StepError as error:
        raise PermanentError(f"training failed: {error}\n{error.tail[-800:]}") from error


@task(name="locate-mlflow-run", **retrying)
def locate_run(model, profile, run_id, overrides):
    maybe_fail("locate_run")
    try:
        found = candidate.find_run(_context(model, profile, run_id, overrides))
    except Exception as error:  # noqa: BLE001 - tracking store trouble is transient
        raise TransientError(f"MLflow store unavailable: {error}") from error
    if not found:
        raise PermanentError("training finished but no MLflow run carries this execution's id")
    return found


@task(name="verify-checksums")
def verify_checksums(model, profile, run_id, overrides, historical_before):
    ctx = _context(model, profile, run_id, overrides)
    if not ctx.checkpoint.is_file():
        raise PermanentError(f"candidate checkpoint missing: {ctx.checkpoint}")
    if candidate.historical_fingerprints() != historical_before:
        raise PermanentError("CRITICAL: a historical checkpoint changed")
    return {"checkpoint": ctx.rel_checkpoint, "md5": candidate.file_md5(ctx.checkpoint)}


@task(name="write-manifest")
def write_manifest(model, profile, run_id, overrides, mlflow_run):
    manifest = candidate.write_manifest(_context(model, profile, run_id, overrides), mlflow_run)
    return {k: manifest[k] for k in ("checkpoint", "checkpoint_md5", "mlflow_run_id")}


@flow(name="solarvision-model-training", log_prints=False)
def training_flow(model: str, profile: str = "smoke", run_id: str | None = None, epochs: int | None = None,
                  confirm_retrain: bool = False, overrides: dict | None = None, lock_owner: str | None = None):
    """Controlled training of one model in an isolated directory (candidates/<id>/ or .smoke/); never touches
    historical checkpoints. profile=candidate needs confirm_retrain=True (explicit launch)."""
    logger = _logger()
    run_id = run_id or f"{'smoke' if profile == 'smoke' else 'cand'}-{(flow_run.id or 'local')[:8]}"
    overrides = dict(overrides or {})
    if epochs:
        overrides.setdefault(candidate.MODELS[model][3], {})["epochs"] = epochs
    if profile == "candidate" and not confirm_retrain:
        raise PermanentError("candidate training requires confirm_retrain=True")
    owner = lock_owner or _owner()
    with exclusive("smoke-sandbox" if profile == "smoke" else f"training-{model}", owner), \
            exclusive("gpu", owner):
        before = candidate.historical_fingerprints()
        if profile == "smoke":
            prepare_smoke_data(model, run_id, overrides)
        validate_inputs(model, profile, run_id, overrides)
        result = train_model(model, profile, run_id, overrides)
        mlflow_run = locate_run(model, profile, run_id, overrides)
        checks = verify_checksums(model, profile, run_id, overrides, before)
        manifest = write_manifest(model, profile, run_id, overrides, mlflow_run)
        log_event(logger, "training_done", model=model, profile=profile, run_id=run_id, train=result["status"], mlflow_run=mlflow_run, **checks)
    return {"model": model, "profile": profile, "run_id": run_id, "train": result["status"], "mlflow_run": mlflow_run,
            "overrides": overrides, **checks, "manifest": manifest}


# ------------------------------------------------------------------------------ evaluation/registration
def load_policy(path=None):
    return yaml.safe_load(Path(path or ROOT / "configs/promotion_policy.yaml").read_text(encoding="utf-8"))


@task(name="evaluate-checkpoint", retries=0, timeout_seconds=STEP_TIMEOUT + 60)
def evaluate_checkpoint(model, profile, run_id, overrides):
    maybe_fail("evaluate")
    ctx = _context(model, profile, run_id, overrides)
    try:
        report = candidate.evaluate(ctx, STEP_TIMEOUT)
    except candidate.StepError as error:
        raise PermanentError(f"evaluation failed: {error}\n{error.tail[-800:]}") from error
    return report


@task(name="compare-with-champion", **retrying)
def compare_with_champion(model, profile, run_id, overrides, report, policy):
    """Same metric on the same test protocol (champion metrics come from the historical test reports)."""
    maybe_fail("compare")
    from src.mlops import registry

    ctx = _context(model, profile, run_id, overrides)
    rule = policy["models"][model]
    metrics = registry.metrics_from_report(report)
    out = {"metric": rule["metric"], "candidate": metrics.get(rule["metric"]), "champion": None, "champion_version": None}
    try:
        client = registry.client(ctx.mlflow_uri)
        version = client.get_model_version_by_alias(ctx.registered_name, policy["champion_alias"])
        out["champion"] = client.get_run(version.run_id).data.metrics.get(rule["metric"])
        out["champion_version"] = int(version.version)
    except Exception as error:  # noqa: BLE001
        if "not found" not in str(error).lower() and "alias" not in str(error).lower() and "RESOURCE_DOES_NOT_EXIST" not in str(error):
            raise TransientError(f"registry unavailable: {error}") from error
    return out


@task(name="reevaluate-champion", retries=0, timeout_seconds=STEP_TIMEOUT + 60)
def reevaluate_champion(model, profile, run_id, overrides, comparison):
    """Compatible protocol: evaluate the (verified) champion checkpoint on the SAME test split as the candidate,
    instead of comparing the candidate with metrics measured on another split. Works on a copy of the champion
    checkpoint inside ``candidates/<id>-champion/``; the historical file is only read."""
    maybe_fail("reevaluate")
    from src.inference import serving
    from src.mlops import registry

    ctx = _context(model, profile, run_id, overrides)
    if profile != "candidate" or comparison.get("champion_version") is None:
        return {**comparison, "protocol": "champion_reported_metric"}
    client = registry.client(ctx.mlflow_uri)
    version = client.get_model_version_by_alias(ctx.registered_name, "champion")
    relative, md5 = serving.version_checkpoint({**client.get_run(version.run_id).data.tags, **version.tags})
    problems = serving.verify_checkpoint(relative, md5)
    if problems:
        raise PermanentError("champion checkpoint failed verification: " + "; ".join(problems))
    champion_ctx = _context(model, "candidate", f"{run_id}-champion", overrides)
    champion_ctx.checkpoint.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / relative, champion_ctx.checkpoint)
    try:
        report = candidate.evaluate(champion_ctx, STEP_TIMEOUT)
    except candidate.StepError as error:
        raise PermanentError(f"champion re-evaluation failed: {error}\n{error.tail[-800:]}") from error
    finally:
        champion_ctx.checkpoint.unlink(missing_ok=True)  # only the copy; the report is kept as evidence
    value = registry.metrics_from_report(report).get(comparison["metric"])
    return {**comparison, "champion_reported": comparison["champion"], "champion": value,
            "protocol": "champion_reevaluated_on_candidate_test_split"}


def decide(ctx, comparison, policy):
    """Eligibility decision with explicit reasons (never promotes anything by itself)."""
    rule = policy["models"][ctx.model]
    reasons, value = [], comparison["candidate"]
    if ctx.profile == "smoke" and policy.get("smoke_is_never_eligible", True):
        reasons.append("smoke profile results are wiring checks, never eligible")
    if value is None:
        reasons.append(f"metric {rule['metric']} missing from the evaluation report")
    else:
        if value < rule["floor"]:
            reasons.append(f"{rule['metric']} {value:.4f} below quality floor {rule['floor']}")
        champion = comparison["champion"]
        if policy.get("require_beating_champion", True) and champion is not None and value <= champion + rule["min_delta"]:
            reasons.append(f"{rule['metric']} {value:.4f} does not beat champion v{comparison['champion_version']} ({champion:.4f})")
    return {"eligible": not reasons, "reasons": reasons or ["all quality criteria met"], **comparison, "floor": rule["floor"]}


@task(name="export-artifacts", **retrying)
def export_artifacts(model, profile, run_id, overrides, mlflow_run, onnx):
    """ONNX export (when available for the model) and checkpoint/report/manifest logged on the MLflow run."""
    maybe_fail("export")
    import mlflow

    ctx = _context(model, profile, run_id, overrides)
    exported = []
    try:
        if onnx and model == "resnet18":
            candidate.run_module(ctx, "scripts.export_resnet18_onnx", STEP_TIMEOUT)
        elif onnx and model in ("panel", "defect"):
            subprocess.run([sys.executable, "-m", "src.detection.export_onnx", model], cwd=ROOT, env=ctx.env(), check=True, capture_output=True, timeout=STEP_TIMEOUT)
        mlflow.set_tracking_uri(ctx.mlflow_uri)
        with mlflow.start_run(run_id=mlflow_run):
            for path in (ctx.report, ctx.manifest, *ctx.checkpoint.parent.glob("*.onnx"), *ctx.root.glob("models/onnx/*.onnx")):
                if Path(path).is_file():
                    mlflow.log_artifact(str(path), artifact_path="exported")
                    exported.append(Path(path).name)
    except (subprocess.SubprocessError, candidate.StepError) as error:
        raise PermanentError(f"artifact export failed: {error}") from error
    except Exception as error:  # noqa: BLE001 - tracking store trouble is transient
        raise TransientError(f"MLflow artifact logging failed: {error}") from error
    return sorted(set(exported))


@task(name="register-candidate", **retrying)
def register_candidate(model, profile, run_id, overrides, mlflow_run):
    maybe_fail("register")
    ctx = _context(model, profile, run_id, overrides)
    try:
        return candidate.register(ctx, mlflow_run)
    except candidate.StepError as error:
        raise PermanentError(str(error)) from error
    except Exception as error:  # noqa: BLE001
        raise TransientError(f"registry unavailable: {error}") from error


@task(name="record-decision", **retrying)
def record_decision(model, profile, run_id, overrides, mlflow_run, version, decision):
    maybe_fail("record_decision")
    from src.mlops import registry

    ctx = _context(model, profile, run_id, overrides)
    try:
        client = registry.client(ctx.mlflow_uri)
        client.set_model_version_tag(ctx.registered_name, str(version), "promotion.eligible", str(decision["eligible"]).lower())
        client.set_model_version_tag(ctx.registered_name, str(version), "promotion.reasons", "; ".join(decision["reasons"])[:5000])
        client.set_tag(mlflow_run, "promotion.eligible", str(decision["eligible"]).lower())
    except Exception as error:  # noqa: BLE001
        raise TransientError(f"registry unavailable: {error}") from error
    create_markdown_artifact(
        key="promotion-decision",
        markdown=f"## {ctx.registered_name} v{version} — eligible: **{decision['eligible']}**\n\n"
                 + "\n".join(f"- {r}" for r in decision["reasons"]) + f"\n\nmetric `{decision['metric']}`: candidate {decision['candidate']}, champion {decision['champion']}",
    )


@flow(name="solarvision-evaluation-registration", log_prints=False)
def evaluation_registration_flow(model: str, profile: str = "smoke", run_id: str | None = None, overrides: dict | None = None,
                                 policy_path: str | None = None, export_onnx: bool = True, register_model: bool = True,
                                 lock_owner: str | None = None, champion_reeval: bool = False):
    """Evaluate the candidate checkpoint, compare with the champion, check the quality policy, export artifacts,
    register a NEW version (no alias) and record the promotion-eligibility decision. Never changes an alias."""
    logger = _logger()
    if not run_id:
        raise PermanentError("run_id (candidate id / orchestration id) is required")
    overrides = overrides or {}
    policy = load_policy(policy_path)
    owner = lock_owner or _owner()
    with exclusive("smoke-sandbox" if profile == "smoke" else f"registry-{model}", owner):
        ctx = _context(model, profile, run_id, overrides)
        if not ctx.checkpoint.is_file():
            raise PermanentError(f"no checkpoint to evaluate: {ctx.rel_checkpoint}")
        mlflow_run = locate_run(model, profile, run_id, overrides)
        report = evaluate_checkpoint(model, profile, run_id, overrides)
        comparison = compare_with_champion(model, profile, run_id, overrides, report, policy)
        if champion_reeval:
            comparison = reevaluate_champion(model, profile, run_id, overrides, comparison)
        decision = decide(ctx, comparison, policy)
        candidate.write_manifest(ctx, mlflow_run)  # now also describes the evaluation report
        exported = export_artifacts(model, profile, run_id, overrides, mlflow_run, export_onnx)
        version = None
        if register_model:
            version = register_candidate(model, profile, run_id, overrides, mlflow_run)
            record_decision(model, profile, run_id, overrides, mlflow_run, version, decision)
        log_event(logger, "evaluation_done", model=model, profile=profile, run_id=run_id, version=version, exported=exported, **{k: decision[k] for k in ("eligible", "reasons")})
    return {"model": model, "profile": profile, "run_id": run_id, "mlflow_run": mlflow_run, "version": version,
            "exported": exported, "decision": decision}


# ------------------------------------------------------------------------------------- end to end
@flow(name="solarvision-ml-pipeline", log_prints=False)
def ml_pipeline_flow(profile: str = "smoke", model: str = "resnet18", run_id: str | None = None, epochs: int | None = None,
                     confirm_full: bool = False, overrides: dict | None = None, policy_path: str | None = None,
                     export_onnx: bool = True, cleanup_smoke: bool = False, data_mode: str = "auto",
                     champion_reeval: bool = False):
    """Ingestion -> validation -> preprocessing -> training -> evaluation -> registration.

    profile=smoke: wiring check on tiny data in .smoke/ (never eligible, never in the scientific registry).
    profile=full : real candidate retraining; needs confirm_full=True and a candidate id (explicit trigger)."""
    logger = _logger()
    if profile not in ("smoke", "full"):
        raise PermanentError("profile must be 'smoke' or 'full'")
    if profile == "full" and not (confirm_full and run_id):
        raise PermanentError("profile=full requires confirm_full=True and an explicit run_id (candidate id)")
    stage_profile, ctx_profile = ("full", "candidate") if profile == "full" else ("smoke", "smoke")
    run_id = run_id or f"smoke-{(flow_run.id or 'local')[:8]}"
    owner = _owner()
    started = time.time()
    try:
        with exclusive(f"pipeline-{profile}", owner):
            data = data_preparation_flow(profile=stage_profile, confirm_full=confirm_full, lock_owner=owner, mode=data_mode)
            trained = training_flow(model=model, profile=ctx_profile, run_id=run_id, epochs=epochs,
                                    confirm_retrain=(profile == "full"), overrides=overrides, lock_owner=owner)
            evaluated = evaluation_registration_flow(model=model, profile=ctx_profile, run_id=run_id, overrides=overrides,
                                                    policy_path=policy_path, export_onnx=export_onnx, lock_owner=owner,
                                                    champion_reeval=champion_reeval)
    finally:
        if cleanup_smoke and profile == "smoke":
            cleanup_temp(run_id)
    log_event(logger, "pipeline_done", profile=profile, model=model, run_id=run_id, seconds=round(time.time() - started, 1))
    return {"profile": profile, "model": model, "run_id": run_id, "data": data["stages"], "training": trained["train"],
            "version": evaluated["version"], "eligible": evaluated["decision"]["eligible"], "reasons": evaluated["decision"]["reasons"],
            "decision": evaluated["decision"], "mlflow_run": evaluated["mlflow_run"]}


def cleanup_temp(run_id):
    """Remove temporary smoke artifacts of this execution (never anything outside .smoke/)."""
    smoke = (ROOT / ".smoke").resolve()
    for child in list(smoke.glob("*")):
        if child.resolve().parent == smoke and child.name in {"models", "runs", "reports", "data"} and child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
