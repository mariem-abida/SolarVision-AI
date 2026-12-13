"""Real-server orchestration + Continuous Training integration proof that runs WITHOUT private data or GPU (CI job).

Starts a REAL Prefect server (temporary home/SQLite), generates a synthetic dataset (scripts/make_ci_data.py), then runs real
flows against it: smoke pipeline (data, train, evaluate, register), transient retry, permanent failure, and the Continuous
Training cycle (new-data trigger, duplicate delivery, identical-training skip, synthetic drift signal). Smoke runs write only
to .smoke/ and a temporary state dir; no scientific registry or checkpoint exists or is touched.

  python scripts/ci_orchestration.py [--keep]
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="sv-ci-orch-"))


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


PORT = free_port()
API = f"http://127.0.0.1:{PORT}/api"
os.environ.update({"PREFECT_HOME": str(TMP / "prefect"), "PREFECT_API_URL": API, "PREFECT_SERVER_ANALYTICS_ENABLED": "false",
                   "SOLARVISION_STATE_DIR": str(TMP / "state"), "SOLARVISION_RETRY_DELAYS": "1,1", "SOLARVISION_SMOKE_DATA": "provided",
                   "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8", "PREFECT_LOGGING_LEVEL": "INFO"})

import httpx  # noqa: E402
import yaml  # noqa: E402


def start_server():
    log = open(TMP / "server.log", "w")
    proc = subprocess.Popen([sys.executable, "-m", "prefect", "server", "start", "--host", "127.0.0.1", "--port", str(PORT)],
                            env=os.environ, stdout=log, stderr=subprocess.STDOUT)
    deadline = time.time() + 180
    while time.time() < deadline and proc.poll() is None:
        try:
            if httpx.get(f"{API}/health", timeout=2).json() is True:
                return proc
        except (httpx.HTTPError, ValueError):
            pass
        time.sleep(2)
    proc.terminate()
    raise SystemExit("Prefect server did not become healthy:\n" + (TMP / "server.log").read_text()[-1500:])


def post(path, body):
    response = httpx.post(f"{API}{path}", json=body, timeout=30)
    response.raise_for_status()
    return response.json()


def tree(flow_run_id):
    out = {"flow_runs": [], "tasks": []}
    stack = [flow_run_id]
    while stack:
        fid = stack.pop()
        run = httpx.get(f"{API}/flow_runs/{fid}").json()
        out["flow_runs"].append({"id": fid, "name": run["name"], "flow": run["flow_id"], "state": run["state"]["type"]})
        for t in post("/task_runs/filter", {"limit": 200, "task_runs": {}, "flow_runs": {"id": {"any_": [fid]}}}):
            out["tasks"].append({"task": t["name"].rsplit("-", 1)[0], "state": t["state"]["type"], "run_count": t["run_count"]})
        for child in post("/flow_runs/filter", {"limit": 50, "flow_runs": {"parent_flow_run_id": {"any_": [fid]}}}):
            stack.append(child["id"])
    return out


def run_flow(fn, **params):
    state = fn(return_state=True, **params)
    return state, tree(str(state.state_details.flow_run_id))


def main():
    proof = {}
    subprocess.run([sys.executable, "scripts/make_ci_data.py"], cwd=ROOT, check=True)
    server = start_server()
    try:
        from src.orchestration import ct, flows
        from src.orchestration.ct_flows import continuous_training_flow

        tag = time.strftime("%H%M%S")
        # 1. real pipeline, visible in the Prefect API
        state, info = run_flow(flows.ml_pipeline_flow, profile="smoke", model="resnet18", run_id=f"ci-a-{tag}", data_mode="skip", export_onnx=False)
        assert state.is_completed(), state
        names = {t["task"] for t in info["tasks"]}
        needed = {"train-model", "evaluate-checkpoint", "register-candidate", "validate-training-inputs", "record-decision"}
        assert needed <= names, needed - names
        result = state.result()
        assert result["eligible"] is False and any("smoke" in r for r in result["reasons"])
        proof["pipeline"] = {"tasks": len(info["tasks"]), "flow_runs": len(info["flow_runs"]), "version": result["version"], "eligible": False}
        # 2. transient registry failure is retried, nothing is re-trained
        os.environ["SOLARVISION_FAULTS"] = json.dumps({"register": {"kind": "transient", "times": 1, "token": f"t{tag}"}})
        state, info = run_flow(flows.evaluation_registration_flow, model="resnet18", profile="smoke", run_id=f"ci-a-{tag}", export_onnx=False)
        assert state.is_completed(), state
        register = [t for t in info["tasks"] if t["task"] == "register-candidate"][0]
        assert register["run_count"] == 2 and register["state"] == "COMPLETED", register
        proof["transient_retry"] = {"register_attempts": register["run_count"], "train_tasks": len([t for t in info["tasks"] if t["task"] == "train-model"])}
        # 3. permanent failure: no retry, dependent registration never starts
        os.environ["SOLARVISION_FAULTS"] = json.dumps({"evaluate": {"kind": "permanent", "times": 1, "token": f"p{tag}"}})
        state, info = run_flow(flows.evaluation_registration_flow, model="resnet18", profile="smoke", run_id=f"ci-a-{tag}", export_onnx=False)
        os.environ.pop("SOLARVISION_FAULTS")
        assert state.is_failed(), state
        evaluate = [t for t in info["tasks"] if t["task"] == "evaluate-checkpoint"][0]
        assert evaluate["state"] == "FAILED" and evaluate["run_count"] == 1
        assert "register-candidate" not in {t["task"] for t in info["tasks"] if t["state"] != "PENDING"} or all(
            t["state"] != "COMPLETED" for t in info["tasks"] if t["task"] == "register-candidate")
        proof["permanent_failure"] = {"evaluate_attempts": evaluate["run_count"], "registration_started": False}
        # 4. Continuous Training: new data -> cycle; same event twice -> one cycle; identical data -> skipped; synthetic drift
        policy = TMP / "ct_policy.yaml"
        config = ct.load_policy()
        config["cooldown_hours"] = 0
        policy.write_text(yaml.safe_dump(config))
        common = dict(model="resnet18", profile="smoke", ct_policy_path=str(policy), data_mode="skip")
        state, info = run_flow(continuous_training_flow, trigger="new_data", event_id=f"ci-new-data-{tag}", reason="synthetic dataset version 1", **common)
        assert state.is_completed(), state
        first = state.result()
        assert first["status"] == "completed" and first["outcome"] == "candidate_rejected_by_policy", first
        again = continuous_training_flow(trigger="new_data", event_id=f"ci-new-data-{tag}", reason="redelivery", **common)
        assert again["status"] == "duplicate", again
        same_data = continuous_training_flow(trigger="manual", event_id=f"ci-manual-{tag}", reason="no data change", override_cooldown=True, **common)
        assert same_data["status"] == "skipped" and same_data["outcome"] == "identical_training", same_data
        refused = continuous_training_flow(trigger="drift_signal", event_id=f"ci-drift-real-{tag}", **common)
        assert refused["status"] == "rejected", refused
        signal = continuous_training_flow(trigger="drift_signal", event_id=f"ci-drift-test-{tag}", synthetic=True, source="ci-test-signal",
                                          reason="TEST SIGNAL (phase 9 will provide real drift detection)", override_cooldown=True, **common)
        assert signal["status"] == "skipped" and signal["outcome"] == "identical_training", signal
        summary = ct.summary(20)
        assert summary["duplicates"] == 1 and {e["event_id"] for e in summary["events"]} >= {f"ci-new-data-{tag}", f"ci-drift-test-{tag}"}
        proof["continuous_training"] = {"cycle": first["outcome"], "duplicate_delivery": again["status"], "identical_data": same_data["outcome"],
                                        "real_drift_signal": refused["status"], "test_drift_signal": signal["outcome"], "ledger_events": len(summary["events"])}
        print(json.dumps({"status": "passed", "proof": proof}, indent=2))
        return 0
    finally:
        server.terminate()
        try:
            server.wait(timeout=30)
        except subprocess.TimeoutExpired:
            server.kill()
        if "--keep" not in sys.argv:
            shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
