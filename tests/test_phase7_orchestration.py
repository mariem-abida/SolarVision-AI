"""Phase 7: orchestration building blocks (no Prefect server needed; integration proof: scripts/verify_orchestration.py)."""

import json
import os

import pytest

from src.mlops import candidate, registry
from src.orchestration import core

pytest.importorskip("prefect")
from src.orchestration import deployments, flows, status  # noqa: E402


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARVISION_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("SOLARVISION_FAULTS", raising=False)


def test_fault_injection_is_inert_by_default_and_counts_attempts(monkeypatch):
    core.maybe_fail("register")  # no env -> nothing happens
    monkeypatch.setenv("SOLARVISION_FAULTS", json.dumps({"register": {"kind": "transient", "times": 2, "token": "t"}}))
    for _ in range(2):
        with pytest.raises(core.TransientError):
            core.maybe_fail("register")
    core.maybe_fail("register")  # third attempt succeeds


def test_only_transient_errors_are_retried():
    class Boom:
        def __init__(self, error):
            self.error = error

        def result(self):
            raise self.error

    assert core.retry_only_transient(None, None, Boom(core.TransientError("x"))) is True
    assert core.retry_only_transient(None, None, Boom(core.PermanentError("x"))) is False
    assert core.retry_only_transient(None, None, Boom(ValueError("x"))) is False


def test_exclusive_lock_conflict_reentrancy_and_stale_reclaim():
    with core.exclusive("gpu", "run-1"):
        with core.exclusive("gpu", "run-1"):  # same execution (parent flow -> sub-flow)
            pass
        with pytest.raises(core.LockBusy):
            with core.exclusive("gpu", "run-2"):
                pass
    with core.exclusive("gpu", "run-2"):  # released on exit
        pass
    core.lock_path("stale").write_text(json.dumps({"pid": 99999999, "proc_start": 0, "owner": "dead"}))
    with core.exclusive("stale", "run-3"):  # crashed holder is reclaimed
        pass


def test_dvc_drift_distinguishes_data_from_code_changes():
    code_only = [[{"changed deps": {"src\\common\\params.py": "modified"}}]]
    data = [[{"changed deps": {"data\\raw\\pvf10": "modified"}}], [{"changed outs": {"models/x.pth": "deleted"}}]]
    assert flows._data_drift(code_only) == []
    assert flows._data_drift(data) == ["data/raw/pvf10", "models/x.pth"]


def test_eligibility_decision_rules():
    policy = flows.load_policy()
    smoke = candidate.Context("resnet18", "smoke", "t")
    real = candidate.Context("resnet18", "candidate", "t")
    comparison = {"metric": "test_macro_f1", "candidate": 0.9, "champion": 0.85, "champion_version": 1}
    assert flows.decide(real, comparison, policy)["eligible"] is True
    assert flows.decide(smoke, comparison, policy)["eligible"] is False  # smoke is never eligible
    low = flows.decide(real, {**comparison, "candidate": 0.7}, policy)
    assert not low["eligible"] and any("quality floor" in r for r in low["reasons"])
    worse = flows.decide(real, {**comparison, "candidate": 0.82}, policy)
    assert not worse["eligible"] and any("beat champion" in r for r in worse["reasons"])
    assert flows.decide(real, {**comparison, "champion": None}, policy)["eligible"] is True  # nothing to beat
    assert not flows.decide(real, {**comparison, "candidate": None}, policy)["eligible"]


def test_contexts_are_isolated_and_protect_historical_artifacts():
    smoke = candidate.Context("panel", "smoke", "s1")
    assert ".smoke" in smoke.rel_checkpoint and ".smoke" in smoke.mlflow_uri
    cand = candidate.Context("vit", "candidate", "ct-1")
    assert cand.rel_checkpoint == "candidates/ct-1/models/classification/vit_tiny_best.pth"
    assert cand.mlflow_uri == "sqlite:///mlflow.db"  # candidates are scientific runs...
    with pytest.raises(ValueError):
        candidate.Context("vit", "candidate", "../x")
    with pytest.raises(ValueError):
        candidate.Context("nope", "smoke", "s")


def test_training_is_skipped_only_for_the_same_completed_run(tmp_path, monkeypatch):
    ctx = candidate.Context("resnet18", "smoke", "same")
    monkeypatch.setattr(candidate.Context, "manifest", tmp_path / "m.json", raising=False)
    ctx.manifest = tmp_path / "m.json"
    ctx.checkpoint = tmp_path / "c.pth"
    ctx.checkpoint.write_bytes(b"w")
    ctx.manifest.write_text(json.dumps({"run_id_label": "same", "checkpoint_md5": candidate.file_md5(ctx.checkpoint)}))
    calls = []
    monkeypatch.setattr(candidate, "run_module", lambda *a, **k: calls.append(a) or "ok")
    assert candidate.train(ctx)["status"] == "skipped_existing" and not calls
    ctx.manifest.write_text(json.dumps({"run_id_label": "other", "checkpoint_md5": candidate.file_md5(ctx.checkpoint)}))
    assert candidate.train(ctx)["status"] == "trained" and calls  # a different run id retrains


def test_deployments_keep_expensive_retraining_off():
    retraining = deployments.DEPLOYMENTS["controlled-retraining"]
    assert retraining[3] is False and retraining[1]["confirm_full"] is False
    assert deployments.DEPLOYMENTS["data-check-scheduled"][1]["profile"] == "smoke"
    assert deployments.DEPLOYMENTS["data-check-scheduled"][3] is True
    assert deployments.DEPLOYMENTS["ml-pipeline-manual"][2] is None


def test_prefect_status_reports_unavailability_explicitly(monkeypatch):
    monkeypatch.setattr(status, "API_URL", "http://127.0.0.1:9/api")
    status._cache.update(at=0.0, value=None)
    result = status.prefect_status(timeout=0.3, ttl=0)
    assert result["status"] == "unavailable" and result["runs"] == [] and "not reachable" in result["explanation"]


def test_prefect_status_maps_real_api_payloads(monkeypatch):
    import httpx

    run = {"id": "r1", "name": "calm-fox", "flow_id": "f1", "state": {"type": "COMPLETED", "name": "Completed"},
           "start_time": "2026-12-12T10:00:00Z", "total_run_time": 12.5}

    def handler(request):
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json=True)
        if request.url.path.endswith("/flow_runs/filter"):
            return httpx.Response(200, json=[run])
        return httpx.Response(200, json=[{"id": "f1", "name": "solarvision-ml-pipeline"}])

    real_client = httpx.Client
    monkeypatch.setattr(
        status.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw)
    )
    status._cache.update(at=0.0, value=None)
    result = status.prefect_status(ttl=0)
    assert result["status"] == "available"
    assert result["runs"][0]["flow"] == "solarvision-ml-pipeline" and result["runs"][0]["duration_seconds"] == 12.5


def test_smoke_runs_are_refused_in_the_scientific_registry(tmp_path, monkeypatch):
    mlflow = pytest.importorskip("mlflow")
    monkeypatch.setattr(registry, "ROOT", tmp_path)
    uri = f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}"  # this IS the scientific store of the patched root
    mlflow.set_tracking_uri(uri)
    client = registry.client(uri)
    exp = client.create_experiment("e", artifact_location=(tmp_path / "a").as_uri())
    run = client.create_run(exp, tags={"run_kind": "smoke"})
    client.set_terminated(run.info.run_id)
    assert registry.is_scientific_store(uri)
    assert "scientific registry" in registry.smoke_refusal(client, run.info.run_id)
    other = f"sqlite:///{(tmp_path / 'smoke.db').as_posix()}"
    assert not registry.is_scientific_store(other)


def test_flows_refuse_expensive_runs_without_explicit_confirmation():
    from prefect.testing.utilities import prefect_test_harness

    with prefect_test_harness():
        state = flows.ml_pipeline_flow(profile="full", model="resnet18", return_state=True)
        assert state.is_failed()
        with pytest.raises(core.PermanentError, match="confirm_full"):
            state.result()
        state = flows.training_flow(model="resnet18", profile="candidate", run_id="x", return_state=True)
        with pytest.raises(core.PermanentError, match="confirm_retrain"):
            state.result()
        assert not os.path.exists(candidate.ROOT / "candidates" / "x")
