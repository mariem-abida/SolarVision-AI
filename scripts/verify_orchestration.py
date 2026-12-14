"""Integration proof of the Prefect orchestration against a REAL local Prefect server (scenarios A-I).

Everything scientific is protected: smoke runs use .smoke/, candidate runs use tiny data + a temporary registry,
historical checkpoints are fingerprinted before/after. Start the stack first:  .\\scripts\\start_prefect.ps1
Usage: python scripts/verify_orchestration.py [--only A,B,...] [--restart]
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PREFECT_API_URL", "http://127.0.0.1:4200/api")
os.environ["SOLARVISION_RETRY_DELAYS"] = "1,1"  # fast retries for the demonstration
TMP = Path(tempfile.mkdtemp(prefix="sv-orch-"))
os.environ["SOLARVISION_STATE_DIR"] = str(TMP / "state")

import httpx  # noqa: E402
import yaml  # noqa: E402

from src.inference import serving  # noqa: E402
from src.mlops import candidate, registry  # noqa: E402
from src.orchestration import flows  # noqa: E402

API = os.environ["PREFECT_API_URL"]
TS = time.strftime("%m%d%H%M%S")
RESULTS = {}


def post(path, body):
    response = httpx.post(f"{API}{path}", json=body, timeout=30)
    response.raise_for_status()
    return response.json()


def tree(flow_run_id):
    """Task runs (name, state, run_count) and child flow runs of a flow-run tree."""
    out = {"flow_runs": [], "tasks": []}
    stack = [flow_run_id]
    while stack:
        fid = stack.pop()
        run = httpx.get(f"{API}/flow_runs/{fid}").json()
        out["flow_runs"].append({"id": fid, "name": run["name"], "state": run["state"]["type"]})
        for t in post("/task_runs/filter", {"limit": 200, "task_runs": {}, "flow_runs": {"id": {"any_": [fid]}}}):
            out["tasks"].append({"flow_run": fid, "task": t["name"].rsplit("-", 1)[0], "state": t["state"]["type"], "run_count": t["run_count"]})
        for child in post("/flow_runs/filter", {"limit": 50, "flow_runs": {"parent_flow_run_id": {"any_": [fid]}}}):
            stack.append(child["id"])
    return out


def run_flow(fn, **params):
    state = fn(return_state=True, **params)
    fid = str(state.state_details.flow_run_id)
    return state, fid, tree(fid)


def names(info):
    return [t["task"] for t in info["tasks"]]


def scenario_A():
    smoke_before = candidate.historical_fingerprints()
    real_db = (ROOT / "mlflow.db").read_bytes()
    state, fid, info = run_flow(flows.ml_pipeline_flow, profile="smoke", model="resnet18", run_id=f"it-a-{TS}")
    result = state.result()
    assert state.is_completed(), state
    assert candidate.historical_fingerprints() == smoke_before
    assert (ROOT / "mlflow.db").read_bytes() == real_db, "scientific MLflow store was modified by a smoke run"
    needed = {"check-raw-sources", "ensure-dvc-stage", "data-quality-checks", "train-model", "evaluate-checkpoint", "register-candidate", "export-artifacts"}
    assert needed <= set(names(info)), needed - set(names(info))
    assert result["eligible"] is False and isinstance(result["version"], int)
    return {"flow_run": fid, "child_flow_runs": [r["id"] for r in info["flow_runs"][1:]], "tasks": len(info["tasks"]), "result": result}


def scenario_B():
    os.environ["SOLARVISION_FAULTS"] = json.dumps({"register": {"kind": "transient", "times": 1, "token": f"b{TS}"}})
    try:
        state, fid, info = run_flow(flows.ml_pipeline_flow, profile="smoke", model="resnet18", run_id=f"it-b-{TS}")
    finally:
        os.environ.pop("SOLARVISION_FAULTS")
    assert state.is_completed(), state
    reg = [t for t in info["tasks"] if t["task"] == "register-candidate"][0]
    train = [t for t in info["tasks"] if t["task"] == "train-model"][0]
    assert reg["run_count"] == 2 and reg["state"] == "COMPLETED", reg
    assert train["run_count"] == 1, "training must not be re-run after a transient registration error"
    return {"flow_run": fid, "register_attempts": reg["run_count"], "train_attempts": train["run_count"]}


def scenario_C():
    os.environ["SOLARVISION_FAULTS"] = json.dumps({"data_quality": {"kind": "permanent", "times": 1, "token": f"c{TS}"}})
    try:
        state, fid, info = run_flow(flows.ml_pipeline_flow, profile="smoke", model="resnet18", run_id=f"it-c-{TS}")
    finally:
        os.environ.pop("SOLARVISION_FAULTS")
    assert state.is_failed(), state
    quality = [t for t in info["tasks"] if t["task"] == "data-quality-checks"][0]
    assert quality["state"] == "FAILED" and quality["run_count"] == 1, "permanent errors are not retried"
    forbidden = {"train-model", "evaluate-checkpoint", "register-candidate", "validate-training-inputs"}
    assert not forbidden & set(names(info)), forbidden & set(names(info))
    assert len(info["flow_runs"]) == 2  # pipeline + data preparation only
    return {"flow_run": fid, "failed_task": quality, "dependents_started": []}


def _temp_registry():
    uri = f"sqlite:///{(TMP / 'registry.db').as_posix()}"
    import mlflow

    mlflow.set_tracking_uri(uri)
    client = registry.client(uri)
    exp = client.create_experiment("SolarVision-PVF10-Classification", artifact_location=(TMP / "art").as_uri())
    name = "SolarVision-ResNet18-PVF10"
    client.create_registered_model(name)
    run = client.create_run(exp, run_name="Registry-ResNet18-PVF10")
    client.set_terminated(run.info.run_id)
    client.create_model_version(name, source="file:///x", run_id=run.info.run_id)
    assert registry.main(["--uri", uri, "sync-evidence"]) == 0  # champion metrics = real historical report
    assert registry.main(["--uri", uri, "promote", name, "1"]) == 0
    return uri, name


def _candidate_overrides(uri):
    return {"paths": {"mlflow_uri": uri, "mlflow_artifacts": str(TMP / "art"), "pvf10_grouped": ".smoke/data/pvf10_grouped"},
            "classification": {"epochs": 1, "batch_size": 4, "patience": 1}}


def scenario_D_E():
    uri, name = _temp_registry()
    out = {}
    # D: candidate (profile full, explicit confirmation) that fails the quality criteria
    before = candidate.historical_fingerprints()
    cid_d = f"it-d-{TS}"
    state, fid, info = run_flow(flows.ml_pipeline_flow, profile="full", model="resnet18", run_id=cid_d, confirm_full=True,
                                data_mode="verify", overrides=_candidate_overrides(uri), export_onnx=False)
    assert state.is_completed(), state
    result = state.result()
    assert result["eligible"] is False and any("below quality floor" in r for r in result["reasons"]), result
    assert any("does not beat champion" in r for r in result["reasons"]), result
    assert registry.main(["--uri", uri, "promote", name, str(result["version"])]) == 1  # refused: not eligible
    client = registry.client(uri)
    assert client.get_registered_model(name).aliases == {"champion": 1}
    out["D"] = {"flow_run": fid, "version": result["version"], "eligible": False, "reasons": result["reasons"], "promotion": "refused", "champion_unchanged": True}
    # E: valid candidate under a lenient test policy -> registered, eligible, promotable in the temporary registry
    policy = TMP / "lenient.yaml"
    policy.write_text(yaml.safe_dump({"champion_alias": "champion", "require_beating_champion": False, "smoke_is_never_eligible": True,
                                      "models": {m: {"metric": "test_macro_f1" if m in ("resnet18", "vit") else "test_map50", "floor": 0.0, "min_delta": 0.0}
                                                 for m in ("resnet18", "vit", "panel", "defect")}}))
    cid_e = f"it-e-{TS}"
    state, fid, info = run_flow(flows.ml_pipeline_flow, profile="full", model="resnet18", run_id=cid_e, confirm_full=True,
                                data_mode="verify", overrides=_candidate_overrides(uri), policy_path=str(policy), export_onnx=True)
    assert state.is_completed(), state
    result = state.result()
    assert result["eligible"] is True and result["version"] == 3, result
    assert registry.main(["--uri", uri, "promote", name, "3"]) == 0
    serving.SERVED = {"classifier": name}
    resolved = serving.resolve_champions(uri)["classifier"]
    historical_md5 = serving.lock_md5("models/classification/resnet18_best.pth")
    assert resolved["md5"] != historical_md5 and "candidates/" in str(resolved["path"]).replace("\\", "/")
    assert registry.main(["--uri", uri, "rollback", name]) == 0
    assert candidate.historical_fingerprints() == before
    out["E"] = {"flow_run": fid, "version": 3, "eligible": True, "promoted_in_temp_registry": True,
                "serving_resolved_candidate_md5": resolved["md5"], "historical_dvc_lock_md5": historical_md5, "rolled_back_to": 1}
    return out


def scenario_F():
    rid = f"it-f-{TS}"
    os.environ["SOLARVISION_FAULTS"] = json.dumps({"evaluate": {"kind": "permanent", "times": 1, "token": f"f{TS}"}})
    try:
        state1, fid1, info1 = run_flow(flows.ml_pipeline_flow, profile="smoke", model="resnet18", run_id=rid)
        assert state1.is_failed()
        ckpt = ROOT / ".smoke/models/classification/resnet18_best.pth"
        md5_1 = candidate.file_md5(ckpt)
        state2, fid2, info2 = run_flow(flows.ml_pipeline_flow, profile="smoke", model="resnet18", run_id=rid)
    finally:
        os.environ.pop("SOLARVISION_FAULTS")
    assert state2.is_completed(), state2
    result = state2.result()
    assert result["training"] == "skipped_existing", result
    assert candidate.file_md5(ckpt) == md5_1
    return {"failed_run": fid1, "resumed_run": fid2, "training_on_resume": result["training"], "checkpoint_md5_unchanged": True}


def scenario_G():
    from src.orchestration import deployments
    import asyncio

    problems, report = asyncio.run(deployments.check())
    assert not problems, problems
    dep = {d["name"]: d for d in httpx.post(f"{API}/deployments/filter", json={}).json()}
    scheduled = {n: len(post("/flow_runs/filter", {"limit": 50, "flow_runs": {"state": {"type": {"any_": ["SCHEDULED"]}}}, "deployments": {"id": {"any_": [d["id"]]}}}))
                 for n, d in dep.items()}
    assert scheduled["data-check-scheduled"] >= 1 and scheduled["controlled-retraining"] == 0 and scheduled["ml-pipeline-manual"] == 0
    from prefect.deployments import run_deployment

    started = time.time()
    fr = run_deployment("solarvision-data-preparation/data-check-scheduled", timeout=600, as_subflow=False)
    assert fr.state.is_completed(), fr.state
    return {"deployments": report, "scheduled_runs": scheduled, "worker_executed_run": str(fr.id), "seconds": round(time.time() - started, 1)}


def scenario_I():
    now = candidate.historical_fingerprints()
    lock = {k: serving.lock_md5(p) for k, p in {"resnet18": "models/classification/resnet18_best.pth", "vit": "models/classification/vit_tiny_best.pth",
            "panel": serving.DEFAULTS["panel"], "defect": serving.DEFAULTS["defect"]}.items()}
    expected = {"resnet18": "a1ee681dc6a56812052991055b5dfa4c", "vit": "c547ed38816dc2c457a896637f4d18c5",
                "panel": "f5761c268d07611d9dc9cd71b0c2ad42", "defect": "4d815a40465075feef89c34c2da80b77"}
    now = {("resnet18" if k == "classifier" else k): v for k, v in now.items()}
    assert now == expected == lock, (now, lock)
    return {"checkpoints_md5": expected, "match_dvc_lock": True}


def scenario_H():
    """Stop/restart the Prefect stack and prove the run history survives."""
    before = {r["id"]: r["state"]["type"] for r in post("/flow_runs/filter", {"limit": 200, "flow_runs": {"state": {"type": {"any_": ["COMPLETED", "FAILED"]}}}})}
    deps_before = sorted(d["name"] for d in httpx.post(f"{API}/deployments/filter", json={}).json())
    ps = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    subprocess.run([*ps, str(ROOT / "scripts/stop_prefect.ps1")], cwd=ROOT, timeout=120, **quiet)
    time.sleep(3)
    try:
        httpx.get(f"{API}/health", timeout=3)
        raise AssertionError("Prefect still answering after stop")
    except httpx.HTTPError:
        pass
    subprocess.run([*ps, str(ROOT / "scripts/start_prefect.ps1"), "-NoDeploy"], cwd=ROOT, timeout=300, **quiet)
    after = {r["id"]: r["state"]["type"] for r in post("/flow_runs/filter", {"limit": 200, "flow_runs": {"state": {"type": {"any_": ["COMPLETED", "FAILED"]}}}})}
    deps_after = sorted(d["name"] for d in httpx.post(f"{API}/deployments/filter", json={}).json())
    assert before.items() <= after.items(), "history lost"
    assert deps_before == deps_after
    return {"runs_before_restart": len(before), "runs_after_restart": len(after), "history_preserved": True, "deployments": deps_after}


def cleanup():
    """Remove only this script's temporary candidate directories and temp registry."""
    base = (ROOT / "candidates").resolve()
    for path in list(base.glob(f"it-*-{TS}")):
        if path.resolve().parent == base and path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
    shutil.rmtree(TMP, ignore_errors=True)


SCENARIOS = {"A": scenario_A, "B": scenario_B, "C": scenario_C, "D_E": scenario_D_E, "F": scenario_F, "G": scenario_G, "I": scenario_I}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="")
    parser.add_argument("--restart", action="store_true", help="also run scenario H (stops/restarts Prefect)")
    args = parser.parse_args()
    chosen = [s for s in SCENARIOS if not args.only or s in args.only.split(",")]
    failures = {}
    for name in chosen:
        started = time.time()
        try:
            RESULTS[name] = SCENARIOS[name]()
            print(f"PASS {name} ({time.time() - started:.0f}s)", flush=True)
        except Exception as error:  # noqa: BLE001 - report every scenario
            failures[name] = f"{type(error).__name__}: {error}"
            print(f"FAIL {name}: {failures[name]}", flush=True)
    if args.restart:
        try:
            RESULTS["H"] = scenario_H()
            print("PASS H", flush=True)
        except Exception as error:  # noqa: BLE001
            failures["H"] = f"{type(error).__name__}: {error}"
            print(f"FAIL H: {failures['H']}", flush=True)
    cleanup()
    print(json.dumps({"results": RESULTS, "failures": failures}, indent=2, default=str))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
