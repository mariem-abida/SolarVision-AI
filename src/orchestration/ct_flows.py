"""Continuous Training flows (phase 8). They sequence existing building blocks only:

  trigger -> ledger/dedup -> data fingerprint -> gates (new data, identical training, cooldown, approval)
  -> ml_pipeline_flow (validation, data prep, isolated candidate training, MLflow, evaluation on a compatible
  protocol, quality policy, registration) -> controlled promotion -> deploy + real inference check -> rollback.

A smoke run never reaches the scientific registry; historical checkpoints are never touched (candidate profile).
"""

import time
from pathlib import Path

from prefect import flow, get_run_logger, task
from prefect.runtime import flow_run

from src.mlops import registry
from src.orchestration import ct
from src.orchestration.core import PermanentError, exclusive, log_event, maybe_fail
from src.orchestration.flows import _context, _owner, load_policy, ml_pipeline_flow

ROOT = Path(__file__).resolve().parents[2]
SERVED_KEY = {"resnet18": "classifier", "panel": "panel", "defect": "defect"}  # vit is not served by the API


def _champion_version(uri, name):
    try:
        return int(registry.client(uri).get_model_version_by_alias(name, "champion").version)
    except Exception:  # noqa: BLE001 - no champion yet / alias missing
        return None


@task(name="ct-record-event")
def record_event(trigger, model, profile, event_id, reason, payload, synthetic, source, ct_policy_path, scope="real"):
    return ct.submit_event(trigger, model, profile, event_id=event_id, reason=reason, payload=payload, synthetic=synthetic,
                           source=source, policy=ct.load_policy(ct_policy_path), scope=scope)


@task(name="ct-assess-gates")
def assess(event_id, trigger, model, profile, payload, overrides, epochs, ct_policy_path, override_cooldown, scope="real", synthetic=False):
    policy = ct.load_policy(ct_policy_path)
    maybe_fail("ct_assess")
    ctx = _context(model, "smoke" if profile == "smoke" else "candidate", "ct-fingerprint", overrides)
    fingerprint = ct.data_fingerprint(model, ctx.params())
    hyper = {"epochs": min(epochs or policy["max_epochs"], policy["max_epochs"]) if profile == "full" else "smoke", "overrides": overrides or {}}
    key = ct.idempotency_key(model, profile, fingerprint, hyper)
    event = {"trigger": trigger, "model": model, "profile": profile, "payload": payload or {}, "scope": scope, "synthetic": synthetic}
    gate = ct.check_gates(event, fingerprint, key, policy, override_cooldown=override_cooldown)
    return {"fingerprint": fingerprint, "idem_key": key, "gate": gate, "registered_name": ctx.registered_name, "mlflow_uri": ctx.mlflow_uri,
            "sample_dir": str(ROOT / ctx.params()["paths"]["pvf10_grouped"] / "test")}


@task(name="ct-promote")
def promote(uri, name, version, require_better):
    maybe_fail("ct_promote")
    return registry.main(["--uri", uri, "promote", name, str(version), *(["--require-better"] if require_better else [])]) == 0


@task(name="ct-rollback")
def rollback(uri, name):
    return registry.main(["--uri", uri, "rollback", name]) == 0


@task(name="ct-verify-serving", retries=0, timeout_seconds=900)
def verify_serving(uri, served_key, image, version, md5):
    maybe_fail("ct_verify")
    return ct.probe_api(uri, served_key, str(image) if image else None, expect_version=version, expect_md5=md5) if image else {
        "ok": False, "checks": {}, "error": "no sample image available for a real inference check"}


@flow(name="solarvision-ct-deploy", log_prints=False)
def ct_deploy_flow(model: str, registry_uri: str, name: str, version: int, previous_version: int | None, sample_dir: str,
                   expected_md5: str | None = None, rollback_on_failure: bool = True):
    """Load the promoted champion into a REAL FastAPI (registry mode), check version/md5 and run a real inference.
    On failure, move the alias back to the previous champion and verify that the old version serves again."""
    logger = get_run_logger()
    key = SERVED_KEY.get(model)
    if key is None:
        return {"status": "not_served", "detail": f"{model} is not served by the API"}
    image = ct.find_sample_image(sample_dir)
    first = verify_serving(registry_uri, key, image, version, expected_md5)
    if first["ok"]:
        log_event(logger, "deployment_verified", model=model, version=version, checks=first["checks"])
        return {"status": "deployed_verified", "version": version, "checks": first["checks"]}
    log_event(logger, "deployment_failed", model=model, version=version, error=first["error"])
    if not rollback_on_failure or previous_version is None:
        raise PermanentError(f"deployment of {name} v{version} failed and no rollback was possible: {first['error']}")
    if not rollback(registry_uri, name):
        raise PermanentError(f"deployment of {name} v{version} failed and the registry rollback was refused: {first['error']}")
    second = verify_serving(registry_uri, key, image, previous_version, None)
    if not second["ok"]:
        raise PermanentError(f"rollback to v{previous_version} could not be verified: {second['error']}")
    log_event(logger, "rollback_verified", model=model, restored_version=previous_version)
    return {"status": "rolled_back", "failed_version": version, "restored_version": previous_version, "error": first["error"], "checks": second["checks"]}


@flow(name="solarvision-continuous-training", log_prints=False)
def continuous_training_flow(trigger: str = "manual", model: str = "resnet18", profile: str = "smoke", event_id: str | None = None,
                             reason: str = "", synthetic: bool = False, payload: dict | None = None, confirm_full: bool = False,
                             overrides: dict | None = None, policy_path: str | None = None, ct_policy_path: str | None = None,
                             auto_promote: bool | None = None, deploy_target: str = "none", override_cooldown: bool = False,
                             epochs: int | None = None, export_onnx: bool = False, source: str = "prefect", data_mode: str | None = None):
    """One CT cycle for one trigger event. Idempotent per event_id and per (model, profile, data version, hyper-parameters)."""
    logger = get_run_logger()
    if profile not in ("smoke", "full") or deploy_target not in ("none", "local-api"):
        raise PermanentError("profile must be smoke|full and deploy_target none|local-api")
    policy = ct.load_policy(ct_policy_path)
    scope = ct.resolve_scope(synthetic, overrides)
    received = record_event(trigger, model, profile, event_id, reason, payload, synthetic, source, ct_policy_path, scope)
    if received["status"] != "accepted":
        log_event(logger, "ct_event_not_started", **received)
        return received
    event_id = received["event_id"]
    failure_recorded = False
    ct.update_event(event_id, flow_run_id=str(flow_run.id))
    try:
        info = assess(event_id, trigger, model, profile, payload, overrides, epochs, ct_policy_path, override_cooldown, scope, synthetic)
        if not info["gate"]["proceed"]:
            ct.update_event(event_id, status="skipped", outcome=info["gate"]["outcome"], detail=info["gate"]["detail"], idem_key=info["idem_key"])
            log_event(logger, "ct_skipped", event_id=event_id, **info["gate"])
            return {"status": "skipped", "event_id": event_id, **info["gate"]}
        approved = confirm_full or (trigger != "manual" and policy["allow_automatic_full"])
        if profile == "full" and not approved:
            detail = "profile=full needs confirm_full=true (or allow_automatic_full in the CT policy for non-manual triggers)"
            ct.update_event(event_id, status="skipped", outcome="needs_approval", detail=detail, idem_key=info["idem_key"])
            return {"status": "skipped", "event_id": event_id, "outcome": "needs_approval", "detail": detail}
        key, uri, name = info["idem_key"], info["mlflow_uri"], info["registered_name"]
        run_id = f"ct-{model}-{key[:8]}-{time.strftime('%m%d%H%M%S')}"
        with exclusive("ct-global", _owner()):  # one retraining at a time (resource limit + concurrency protection)
            if not ct.begin_training(key, model, profile, run_id, event_id, info["fingerprint"], scope):
                ct.update_event(event_id, status="skipped", outcome="identical_training", detail="claimed by a concurrent identical event", idem_key=key)
                return {"status": "skipped", "event_id": event_id, "outcome": "identical_training"}
            ct.update_event(event_id, status="running", run_id=run_id, idem_key=key)
            before = _champion_version(uri, name) if profile == "full" else None
            try:
                result = ml_pipeline_flow(profile=profile, model=model, run_id=run_id, confirm_full=(profile == "full"),
                                          epochs=min(epochs or policy["max_epochs"], policy["max_epochs"]) if profile == "full" else None,
                                          overrides=overrides, policy_path=policy_path, export_onnx=export_onnx,
                                          data_mode=data_mode or ("verify" if profile == "full" else "auto"), champion_reeval=bool(policy["reevaluate_champion"]) and profile == "full")
            except Exception as error:
                failure_recorded = True
                ct.finish_training(key, "failed")
                after = _champion_version(uri, name) if profile == "full" else None
                ct.update_event(event_id, status="failed", outcome="training_failed", detail=f"{error} | champion before={before} after={after}")
                log_event(logger, "ct_training_failed", event_id=event_id, run_id=run_id, champion_before=before, champion_after=after)
                raise
            ct.finish_training(key, "completed")
            ct.remember_fingerprint(model, profile, info["fingerprint"], scope)
        outcome, deployment = "candidate_rejected_by_policy", None
        out = {"status": "completed", "event_id": event_id, "run_id": run_id, "version": result["version"], "eligible": result["eligible"],
               "reasons": result["reasons"], "protocol": result["decision"].get("protocol", "champion_reported_metric")}
        if result["eligible"] and profile == "full":
            promote_now = policy["auto_promote"] if auto_promote is None else auto_promote
            outcome = "candidate_registered_awaiting_promotion"
            if promote_now:
                if not promote(uri, name, result["version"], bool(load_policy(policy_path).get("require_beating_champion", True))):
                    outcome = "promotion_refused"
                else:
                    outcome = "promoted"
                    out["promoted_version"], out["previous_champion"] = result["version"], before
                    if deploy_target == "local-api":
                        manifest = ROOT / "candidates" / run_id / "manifest.json"
                        md5 = None
                        if manifest.is_file():
                            import json

                            md5 = json.loads(manifest.read_text(encoding="utf-8")).get("checkpoint_md5")
                        deployment = ct_deploy_flow(model, uri, name, result["version"], before, info["sample_dir"], md5)
                        outcome = "promoted_and_verified" if deployment["status"] == "deployed_verified" else deployment["status"]
                        out["deployment"] = deployment
        out["outcome"] = outcome
        ct.update_event(event_id, status="completed", outcome=outcome, detail="; ".join(result["reasons"]))
        log_event(logger, "ct_done", event_id=event_id, outcome=outcome, run_id=run_id)
        return out
    except Exception as error:
        if not failure_recorded:
            ct.update_event(event_id, status="failed", outcome="flow_error", detail=str(error))
        raise


@flow(name="solarvision-ct-data-watch", log_prints=False)
def ct_data_watch_flow(model: str = "resnet18", profile: str = "smoke", overrides: dict | None = None, ct_policy_path: str | None = None,
                       policy_path: str | None = None, confirm_full: bool = False, auto_promote: bool | None = None, deploy_target: str = "none",
                       epochs: int | None = None):
    """Cheap scheduled check: new data version since the last training? If so, fire a `new_data` CT event."""
    logger = get_run_logger()
    ctx = _context(model, "smoke" if profile == "smoke" else "candidate", "ct-fingerprint", overrides)
    fingerprint = ct.data_fingerprint(model, ctx.params())
    if fingerprint is None or fingerprint == ct.last_fingerprint(model, profile, ct.resolve_scope(False, overrides)):
        log_event(logger, "ct_no_new_data", model=model, profile=profile, fingerprint=fingerprint)
        return {"status": "no_new_data", "fingerprint": fingerprint}
    event_id = ct.derive_event_id("new_data", model, profile, fingerprint)
    return continuous_training_flow(trigger="new_data", model=model, profile=profile, event_id=event_id,
                                    reason=f"data version {fingerprint}", overrides=overrides, ct_policy_path=ct_policy_path,
                                    policy_path=policy_path, confirm_full=confirm_full, source="data-watch", auto_promote=auto_promote,
                                    deploy_target=deploy_target, epochs=epochs)


@flow(name="solarvision-drift-watch", log_prints=False)
def drift_watch_flow(domain: str = "classify", confirm_full: bool = False, overrides: dict | None = None, ct_policy_path: str | None = None,
                     policy_path: str | None = None, monitoring_config: str | None = None, db_path: str | None = None, origin: str = "production",
                     auto_promote: bool | None = None, deploy_target: str = "none", epochs: int | None = None):
    """Phase 9: turn CONFIRMED monitoring drift into a CT event. No confirmed drift => nothing is recorded. The CT gates then require
    validated labels and NEW labelled data; profile=full still needs approval; promotion stays governed by the quality policy."""
    from pathlib import Path

    from src.monitoring import config as monitor_config
    from src.monitoring import ct_bridge

    logger = get_run_logger()
    cfg = monitor_config.load(monitoring_config)
    decision = ct_bridge.assess(domain, cfg, Path(db_path) if db_path else None, origin, ct.load_policy(ct_policy_path))
    if not decision["emit"]:
        log_event(logger, "drift_watch_no_signal", domain=domain, **decision)
        return {"status": "no_signal", **decision}
    log_event(logger, "drift_watch_signal", domain=domain, event_id=decision["event_id"], labeled=decision["payload"]["labeled_samples"])
    result = continuous_training_flow(trigger="drift_signal", model=decision["model"], profile="full", event_id=decision["event_id"], reason=decision["reason"],
                                      payload=decision["payload"], confirm_full=confirm_full, overrides=overrides, policy_path=policy_path,
                                      ct_policy_path=ct_policy_path, auto_promote=auto_promote, deploy_target=deploy_target, epochs=epochs, source="monitoring")
    return {"status": "signal_sent", "event_id": decision["event_id"], "ct": result, "states": decision["states"]}
