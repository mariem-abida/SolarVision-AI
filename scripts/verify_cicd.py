"""Phase 8 proof: CI/CD/CT scenarios A-N against REAL components (docker, Kind, Prefect server, FastAPI, MLflow copy).

  python scripts/verify_cicd.py --only C,B,A,D,E        # CI/CD (needs Docker Desktop + the kind-solarvision cluster)
  python scripts/verify_cicd.py --only F,H,I,K,J,L,M    # CT (needs the Prefect stack: .\\scripts\\start_prefect.ps1)

Safety: scientific registry = READ-ONLY (candidates, promotions, rollbacks happen in a sqlite copy); training uses tiny
copies of the smoke data; the existing `solarvision` namespace is never modified (staging = solarvision-staging, the
promotion rehearsal = solarvision-prodtest); checkpoints and mlflow.db are fingerprinted before/after.
"""

import argparse
import hashlib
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
os.environ["SOLARVISION_RETRY_DELAYS"] = "1,1"
os.environ.setdefault("SOLARVISION_CT_SCOPE", "test")  # validation events never count as real CT history
TMP = Path(tempfile.mkdtemp(prefix="sv-cicd-"))
TS = time.strftime("%m%d%H%M%S")
PY = sys.executable

import httpx  # noqa: E402
import yaml  # noqa: E402

from src.mlops import candidate, registry, release, sandbox  # noqa: E402
from src.orchestration import ct  # noqa: E402

RESULTS, CREATED = {}, []
API = os.environ["PREFECT_API_URL"]


def sh(*cmd, timeout=3600, env=None):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env={**os.environ, **(env or {})})


def json_of(text):
    return json.loads(text[text.index("{"): text.rindex("}") + 1])


def kube_state(namespace):
    done = sh("kubectl", "--context", "kind-solarvision", "-n", namespace, "get", "deployments", "-o", "json")
    return {i["metadata"]["name"]: i["spec"]["template"]["spec"]["containers"][0]["image"] for i in json.loads(done.stdout)["items"]} if done.returncode == 0 else {}


# ================================================================================================ CI / CD
def scenario_C():
    done = sh(PY, "scripts/cd_build.py", timeout=3000)
    assert done.returncode == 0, done.stdout[-800:] + done.stderr[-800:]
    manifest = release.read_json(release.deploy_dir() / "images-latest.json")
    identity = release.worktree_identity()
    assert manifest["version"] == identity["version"] and all(i["tag"].endswith(manifest["version"]) for i in manifest["images"].values())
    inspect = json.loads(sh("docker", "image", "inspect", manifest["images"]["api"]["tag"]).stdout)[0]
    assert inspect["Id"] == manifest["images"]["api"]["id"] and not manifest["pushed"]
    return {"version": manifest["version"], "git_sha": manifest["git_sha"], "dirty": manifest["dirty"],
            "images": {k: {"tag": v["tag"], "id": v["id"][:19], "size_mb": v["size_mb"]} for k, v in manifest["images"].items()},
            "api_served_identity": manifest["images"]["api"]["served_identity"], "scan": "no checkpoint/db/dataset/secret file in /app", "pushed": False}


def scenario_B():
    bad = TMP / "test_deliberately_failing.py"
    bad.write_text("def test_deliberate_failure():\n    assert 1 == 2, 'failure injected to prove that CI blocks deployment'\n")
    before = {ns: kube_state(ns) for ns in ("solarvision", "solarvision-staging")}
    ci = sh(PY, "scripts/ci_local.py", "--only", "backend", "--extra-tests", str(bad), timeout=1800)
    record = release.read_ci_last()
    assert ci.returncode != 0 and record["status"] == "partial-failed", (ci.stdout[-500:], record["status"])
    deploy = sh(PY, "scripts/cd_deploy.py", "deploy", "--env", "staging", timeout=300)
    out = json_of(deploy.stdout)
    assert deploy.returncode != 0 and out["status"] == "blocked" and "deployment blocked" in out["error"], out
    assert {ns: kube_state(ns) for ns in before} == before, "cluster state changed by a blocked deployment"
    return {"ci_status": record["status"], "failed_stage": [s["name"] for s in record["stages"] if not s["ok"]],
            "deploy_status": out["status"], "reason": out["error"], "cluster_unchanged": True}


def scenario_A():
    done = sh(PY, "scripts/ci_local.py", timeout=3600)
    record = release.read_ci_last()
    assert done.returncode == 0 and record["status"] == "passed", done.stdout[-1500:]
    return {"status": record["status"], "version": record["version"], "stages": {s["name"]: {"ok": s["ok"], "seconds": s["seconds"]} for s in record["stages"]}}


def scenario_D():
    manifest = release.read_json(release.deploy_dir() / "images-latest.json")
    production_before = kube_state("solarvision")
    done = sh(PY, "scripts/cd_deploy.py", "deploy", "--env", "staging", "--manifest", str(release.deploy_dir() / "images-latest.json"), timeout=1500)
    out = json_of(done.stdout)
    assert done.returncode == 0 and out["status"] == "deployed", out.get("error")
    smoke = next(s for s in out["steps"] if s["step"] == "smoke")["results"]
    assert smoke["served_version"] == manifest["version"] and smoke["served_environment"] == "staging" and smoke["inference"] == 200
    assert kube_state("solarvision") == production_before, "existing deployment touched"
    return {"namespace": out["namespace"], "version": out["version"], "image_ids": out["images"], "pods": next(s for s in out["steps"] if s["step"] == "rollout")["pods"],
            "smoke": smoke, "production_namespace_unchanged": True, "seconds": out["seconds"], "previous": out["previous"]}


def scenario_E():
    manifest_path = str(release.deploy_dir() / "images-latest.json")
    manifest = release.read_json(manifest_path)
    production_before = kube_state("solarvision")
    done = sh(PY, "scripts/cd_deploy.py", "simulate-failure", "--env", "staging", "--manifest", manifest_path, "--timeout", "80", timeout=1500)
    out = json_of(done.stdout)
    assert out["status"] == "rolled_back" and out["rollback"]["ok"], out
    after = kube_state("solarvision-staging")
    assert after["solarvision-api"] == manifest["images"]["api"]["tag"], after
    smoke = next(s for s in out["rollback"]["steps"] if s["step"] == "smoke-after-rollback")["results"]
    assert smoke["served_version"] == manifest["version"] and smoke["inference"] == 200
    assert kube_state("solarvision") == production_before
    # controlled promotion rehearsal (a separate namespace stands in for production; the real one is refused without confirmation)
    refused_unknown = sh(PY, "scripts/cd_deploy.py", "promote", "--to", "production", "--namespace", "solarvision-prodtest", "--manifest", str(TMP / "none.json"), timeout=60)
    refused_real = sh(PY, "scripts/cd_deploy.py", "promote", "--to", "production", "--manifest", manifest_path, timeout=120)
    assert refused_real.returncode != 0 and "confirm-production" in refused_real.stderr + refused_real.stdout
    promoted = sh(PY, "scripts/cd_deploy.py", "promote", "--to", "production", "--namespace", "solarvision-prodtest", "--manifest", manifest_path, timeout=1500)
    prom = json_of(promoted.stdout)
    assert prom["status"] == "deployed" and kube_state("solarvision-prodtest")["solarvision-api"] == manifest["images"]["api"]["tag"], prom.get("error")
    sh(PY, "scripts/cd_deploy.py", "teardown", "--namespace", "solarvision-prodtest", timeout=400)
    assert kube_state("solarvision") == production_before
    return {"failed_release": out["version"], "failure": out["error"][:200], "status": out["status"], "restored_images": out["rollback"]["restored_images"],
            "smoke_after_rollback": smoke, "seconds": out["seconds"], "promotion_to_rehearsal_namespace": {"status": prom["status"], "version": prom["version"], "namespace": prom["namespace"]},
            "promotion_refused_without_staging_proof_or_manifest": refused_unknown.returncode != 0, "real_production_refused_without_confirmation": True,
            "production_namespace_unchanged": True}


# ====================================================================================================== CT
def prefect_tree(flow_run_id):
    out = {"flow_runs": [], "tasks": []}
    stack = [flow_run_id]
    while stack:
        fid = stack.pop()
        run = httpx.get(f"{API}/flow_runs/{fid}").json()
        out["flow_runs"].append({"id": fid, "name": run["name"], "state": run["state"]["type"]})
        tasks = httpx.post(f"{API}/task_runs/filter", json={"limit": 200, "task_runs": {}, "flow_runs": {"id": {"any_": [fid]}}}).json()
        out["tasks"] += [{"task": t["name"].rsplit("-", 1)[0], "state": t["state"]["type"], "run_count": t["run_count"]} for t in tasks]
        for child in httpx.post(f"{API}/flow_runs/filter", json={"limit": 50, "flow_runs": {"parent_flow_run_id": {"any_": [fid]}}}).json():
            stack.append(child["id"])
    return out


def run_flow(fn, **params):
    state = fn(return_state=True, **params)
    return state, prefect_tree(str(state.state_details.flow_run_id))


class Lab:
    """Temporary registry copy + tiny datasets for the CT scenarios (everything under TMP / .smoke/ct-data)."""

    def __init__(self):
        self.uri, self.artifacts = sandbox.registry_copy(TMP / "registry")
        source = ROOT / ".smoke" / "data" / "pvf10_grouped"
        if not (source / "train").is_dir():
            sh(PY, "-m", "src.data.make_smoke_data", env={"SOLARVISION_PROFILE": "smoke"})
        self.base = ROOT / ".smoke" / "ct-data" / TS
        shutil.copytree(source, self.base / "v1")
        # Content-derived CT event ids are idempotent across runs (that is the point): give every verification run its own data identity.
        first = sorted((self.base / "v1" / "train").rglob("*.*"))[0]
        shutil.copy2(first, first.with_name(f"run-{TS}{first.suffix}"))
        self.policy = TMP / "ct_policy.yaml"
        config = ct.load_policy()
        config["cooldown_hours"] = 0
        self.policy.write_text(yaml.safe_dump(config))
        self.lenient = TMP / "lenient.yaml"
        self.lenient.write_text(yaml.safe_dump({"champion_alias": "champion", "require_beating_champion": False, "smoke_is_never_eligible": True,
                                                "models": {m: {"metric": "test_macro_f1" if m in ("resnet18", "vit") else "test_map50", "floor": 0.0, "min_delta": 0.0}
                                                           for m in ("resnet18", "vit", "panel", "defect")}}))
        self.name = "SolarVision-ResNet18-PVF10"

    def data(self, version, derive_from="v1"):
        target = self.base / version
        if not target.exists():
            shutil.copytree(self.base / derive_from, target)
            for index, extra in enumerate(sorted((target / "train").rglob("*.*"))[:3]):  # a new data version = new files
                shutil.copy2(extra, extra.with_name(f"new-{version}-{index}{extra.suffix}"))
        return f".smoke/ct-data/{TS}/{version}"

    def overrides(self, version):
        return {"paths": {"mlflow_uri": self.uri, "mlflow_artifacts": str(self.artifacts), "pvf10_grouped": self.data(version)},
                "classification": {"epochs": 1, "batch_size": 4, "patience": 1}}

    def client(self):
        return registry.client(self.uri)

    def champion(self):
        return int(self.client().get_model_version_by_alias(self.name, "champion").version)

    def versions(self):
        return sorted(int(v.version) for v in self.client().search_model_versions(f"name='{self.name}'"))

    def track(self, result):
        if result.get("run_id"):
            CREATED.extend([result["run_id"], result["run_id"] + "-champion"])


LAB = None


def lab():
    global LAB
    LAB = LAB or Lab()
    return LAB


def scenario_G():
    """Smoke retraining orchestrated for real by Prefect (visible task tree); never touches the scientific registry."""
    before = (ROOT / "mlflow.db").read_bytes()
    state, info = run_flow(__import__("src.orchestration.ct_flows", fromlist=["x"]).continuous_training_flow, trigger="manual", model="resnet18", profile="smoke",
                           event_id=f"phase8-smoke-{TS}", reason="phase 8 smoke proof", ct_policy_path=str(lab().policy), overrides={"seed": 1000 + int(TS[-6:])})
    assert state.is_completed(), state
    result = state.result()
    names = {t["task"] for t in info["tasks"]}
    assert {"ct-record-event", "ct-assess-gates", "train-model", "evaluate-checkpoint", "register-candidate"} <= names, names
    assert result["outcome"] == "candidate_rejected_by_policy" and result["eligible"] is False
    assert (ROOT / "mlflow.db").read_bytes() == before, "scientific MLflow store modified by a smoke CT cycle"
    CREATED.append(result["run_id"])
    return {"flow_run": info["flow_runs"][0]["id"], "child_flow_runs": [r["id"] for r in info["flow_runs"][1:]], "tasks": len(info["tasks"]), "outcome": result["outcome"], "reasons": result["reasons"]}


def scenario_F_H():
    """F: new data detected by the watch flow -> CT event; H: the candidate fails the quality policy and is not promoted."""
    from src.orchestration.ct_flows import ct_data_watch_flow

    L = lab()
    champion_before, versions_before = L.champion(), L.versions()
    state, info = run_flow(ct_data_watch_flow, model="resnet18", profile="full", overrides=L.overrides("v1"), ct_policy_path=str(L.policy), confirm_full=True)
    assert state.is_completed(), state
    out = state.result()
    L.track(out)
    assert out["status"] == "completed" and out["outcome"] == "candidate_rejected_by_policy", out
    assert any("below quality floor" in r for r in out["reasons"]) and out["protocol"] == "champion_reevaluated_on_candidate_test_split", out
    assert L.champion() == champion_before and len(L.versions()) == len(versions_before) + 1
    tags = L.client().get_model_version(L.name, str(out["version"])).tags
    again = ct_data_watch_flow(model="resnet18", profile="full", overrides=L.overrides("v1"), ct_policy_path=str(L.policy), confirm_full=True)
    assert again["status"] == "no_new_data", again
    event = next(e for e in ct.summary(50)["events"] if e["run_id"] == out["run_id"])
    return {"F": {"first_watch": "new data detected -> CT event", "event_id": event["event_id"], "trigger": event["trigger"], "reason": event["reason"], "second_watch": again["status"],
                  "flow_run": info["flow_runs"][0]["id"]},
            "H": {"flow_run": info["flow_runs"][0]["id"], "version": out["version"], "eligible": False, "reasons": out["reasons"], "protocol": out["protocol"],
                  "registry_tag_promotion_eligible": tags.get("promotion.eligible"), "champion_unchanged": champion_before, "promotion": "none"}}


def scenario_I():
    """Valid candidate (lenient test policy) is promoted in the TEMPORARY registry and loaded by a REAL FastAPI; real inference."""
    from src.orchestration.ct_flows import ct_data_watch_flow

    L = lab()
    state, info = run_flow(ct_data_watch_flow, model="resnet18", profile="full", overrides=L.overrides("v2"), ct_policy_path=str(L.policy), policy_path=str(L.lenient),
                           confirm_full=True, auto_promote=True, deploy_target="local-api")
    assert state.is_completed(), state
    out = state.result()
    L.track(out)
    assert out["outcome"] == "promoted_and_verified" and L.champion() == out["version"], out
    deployment = out["deployment"]
    assert deployment["checks"]["inference_status"] == 200 and str(deployment["checks"]["served"]["version"]) == str(out["version"])
    historical = candidate.file_md5(ROOT / "models/classification/resnet18_best.pth")
    assert deployment["checks"]["served"]["md5"] != historical, "served model must be the candidate, not the historical checkpoint"
    RESULTS["_I_run"] = out
    return {"flow_run": info["flow_runs"][0]["id"], "version": out["version"], "previous_champion": out["previous_champion"], "outcome": out["outcome"], "deployment": deployment}


def scenario_K():
    """The same event received twice never trains twice."""
    from src.orchestration.ct_flows import continuous_training_flow

    L = lab()
    event_id = RESULTS_EVENT["I"]
    trainings_before, versions_before = ct_trainings(), L.versions()
    duplicate = continuous_training_flow(trigger="new_data", model="resnet18", profile="full", event_id=event_id, reason="redelivery", overrides=L.overrides("v2"),
                                         ct_policy_path=str(L.policy), confirm_full=True)
    assert duplicate["status"] == "duplicate", duplicate
    assert ct_trainings() == trainings_before and L.versions() == versions_before
    return {"event_id": event_id, "second_delivery": duplicate["status"], "first_outcome": duplicate["first_outcome"], "trainings_before_after": [trainings_before, ct_trainings()],
            "registry_versions_before_after": [versions_before, L.versions()], "duplicate_deliveries_logged": ct.summary(50)["duplicates"]}


def ct_trainings():
    from contextlib import closing

    with closing(ct.connect()) as conn:
        return conn.execute("select count(*) from trainings").fetchone()[0]


def scenario_J():
    """A promoted version whose deployment verification fails is rolled back to the previous champion (temporary environment)."""
    from src.orchestration.ct_flows import continuous_training_flow, ct_deploy_flow

    L = lab()
    previous = L.champion()
    out = continuous_training_flow(trigger="performance_degradation", model="resnet18", profile="full", event_id=f"phase8-degradation-{TS}", reason="TEST: macro-F1 0.85 -> 0.70",
                                   payload={"metric": "test_macro_f1", "baseline": 0.85, "value": 0.70}, overrides=L.overrides("v3"), ct_policy_path=str(L.policy),
                                   policy_path=str(L.lenient), confirm_full=True, auto_promote=True, deploy_target="none")
    L.track(out)
    assert out["outcome"] == "promoted" and L.champion() == out["version"] > previous, out
    manifest = json.loads((ROOT / "candidates" / out["run_id"] / "manifest.json").read_text())
    checkpoint = ROOT / manifest["checkpoint"]
    with open(checkpoint, "ab") as handle:  # corrupt the freshly promoted checkpoint (a candidate file created by this scenario)
        handle.write(b"\0corrupted-after-promotion")
    deployed = ct_deploy_flow("resnet18", L.uri, L.name, out["version"], previous, str(ROOT / L.data("v3") / "test"), manifest["checkpoint_md5"])
    assert deployed["status"] == "rolled_back" and L.champion() == previous, deployed
    return {"promoted_version": out["version"], "failure": deployed["error"][:240], "status": deployed["status"], "restored_version": deployed["restored_version"],
            "champion_after": L.champion(), "served_after_rollback": deployed["checks"]["served"], "inference_after_rollback": deployed["checks"]["inference_status"]}


def scenario_L():
    """A failing retraining leaves the champion and the registry untouched; the failure is traced."""
    from src.orchestration.ct_flows import continuous_training_flow

    L = lab()
    champion, versions = L.champion(), L.versions()
    os.environ["SOLARVISION_FAULTS"] = json.dumps({"train": {"kind": "permanent", "times": 1, "token": f"l{TS}"}})
    try:
        state, info = run_flow(continuous_training_flow, trigger="schedule", model="resnet18", profile="full", event_id=f"phase8-schedule-{TS}", reason="scheduled check",
                               overrides=L.overrides("v4"), ct_policy_path=str(L.policy), policy_path=str(L.lenient), confirm_full=True, auto_promote=True)
    finally:
        os.environ.pop("SOLARVISION_FAULTS")
    assert state.is_failed(), state
    assert L.champion() == champion and L.versions() == versions
    event = next(e for e in ct.summary(50)["events"] if e["event_id"] == f"phase8-schedule-{TS}")
    assert event["status"] == "failed" and event["outcome"] == "training_failed"
    train = [t for t in info["tasks"] if t["task"] == "train-model"][0]
    return {"flow_run": info["flow_runs"][0]["id"], "flow_state": "FAILED", "ledger": {"status": event["status"], "outcome": event["outcome"]}, "train_attempts": train["run_count"],
            "champion_before_after": [champion, L.champion()], "registry_versions_unchanged": True}


def scenario_M():
    expected = {"resnet18": "a1ee681dc6a56812052991055b5dfa4c", "vit": "c547ed38816dc2c457a896637f4d18c5", "panel": "f5761c268d07611d9dc9cd71b0c2ad42", "defect": "4d815a40465075feef89c34c2da80b77"}
    now = {("resnet18" if k == "classifier" else k): v for k, v in candidate.historical_fingerprints().items()}
    assert now == expected, now
    assert hashlib.md5((ROOT / "mlflow.db").read_bytes()).hexdigest() == MLFLOW_MD5, "scientific mlflow.db changed"
    return {"checkpoints_md5": now, "match_expected_and_dvc_lock": True, "mlflow_db_unchanged": True}


RESULTS_EVENT = {}
MLFLOW_MD5 = hashlib.md5((ROOT / "mlflow.db").read_bytes()).hexdigest()
ORDER = ["C", "B", "A", "D", "E", "G", "F_H", "I", "K", "J", "L", "M"]
SCEN = {"A": scenario_A, "B": scenario_B, "C": scenario_C, "D": scenario_D, "E": scenario_E, "G": scenario_G, "F_H": scenario_F_H, "I": scenario_I,
        "K": scenario_K, "J": scenario_J, "L": scenario_L, "M": scenario_M}


def cleanup():
    base = (ROOT / "candidates").resolve()
    for path in base.glob("ct-resnet18-*"):
        if path.resolve().parent == base and path.is_dir() and path.stat().st_mtime >= START - 5:
            shutil.rmtree(path, ignore_errors=True)
    shutil.rmtree(ROOT / ".smoke" / "ct-data" / TS, ignore_errors=True)
    shutil.rmtree(TMP, ignore_errors=True)


START = time.time()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    wanted = [s.strip() for s in args.only.split(",") if s.strip()] or ORDER
    failures = {}
    try:
        for key in ORDER:
            names = {key, *key.split("_")}
            if not names & set(wanted):
                continue
            started = time.time()
            try:
                RESULTS[key] = SCEN[key]()
                if key == "I":
                    RESULTS_EVENT["I"] = next(e["event_id"] for e in ct.summary(50)["events"] if e["run_id"] == RESULTS["_I_run"]["run_id"])
                print(f"PASS {key} ({time.time() - started:.0f}s)", flush=True)
            except Exception as error:  # noqa: BLE001
                failures[key] = f"{type(error).__name__}: {error}"[:1500]
                print(f"FAIL {key}: {failures[key]}", flush=True)
                if key in ("C", "A"):  # later scenarios depend on them
                    break
    finally:
        RESULTS.pop("_I_run", None)
        record = {"results": RESULTS, "failures": failures, "finished": time.strftime("%Y-%m-%dT%H:%M:%S")}
        release.write_json(release.deploy_dir() / f"verify-cicd-{TS}.json", record)
        print(json.dumps(record, indent=2, default=str))
        cleanup()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
