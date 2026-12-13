"""Phase 6: DVC pipeline definition, params profiles and MLflow registry tooling."""

import hashlib
import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

from src.api.dashboard import _mlflow
from src.common import params, tracking
from src.inference import serving
from src.mlops import registry

ROOT = Path(__file__).resolve().parents[1]
STAGES = yaml.safe_load((ROOT / "dvc.yaml").read_text(encoding="utf-8"))["stages"]


def test_full_profile_keeps_historical_hyperparameters():
    full = params.load("full")
    assert full["seed"] == 42
    assert (
        full["classification"]["epochs"],
        full["classification"]["batch_size"],
        full["classification"]["patience"],
    ) == (15, 8, 5)
    assert full["classification"]["resnet18"]["learning_rate"] == 1e-4
    assert full["classification"]["vit_tiny"]["learning_rate"] == 3e-5
    assert (
        full["detection"]["epochs"],
        full["detection"]["imgsz"],
        full["detection"]["batch"],
    ) == (50, 640, 8)
    assert full["paths"]["mlflow_uri"] == "sqlite:///mlflow.db"


def test_smoke_profile_is_isolated_and_cheap():
    smoke, full = params.load("smoke"), params.load("full")
    assert smoke["classification"]["epochs"] == 1 and smoke["detection"]["epochs"] == 1
    for value in (
        smoke["paths"]["pvf10_grouped"],
        smoke["paths"]["classification_models"],
        smoke["paths"]["mlflow_uri"],
        smoke["detection"]["panel"]["best"],
        smoke["detection"]["defect"]["best"],
    ):
        assert ".smoke" in value
    assert (
        full["paths"]["classification_models"] == "models/classification"
    )  # base params not mutated
    with pytest.raises(ValueError):
        params.load("bogus")


def test_pipeline_stages_are_wired_preprocessing_to_evaluation():
    outs = {}
    for name, stage in STAGES.items():
        for out in stage.get("outs", []):
            outs[next(iter(out)) if isinstance(out, dict) else out] = name

    def parents(name):
        return {
            outs[d]
            for d in STAGES[name]["deps"]
            if d in outs or any(d.startswith(o + "/") for o in outs)
            for d in [next(o for o in outs if d == o or d.startswith(o + "/"))]
        }

    assert parents("prepare_pvf10_grouped") == {"prepare_pvf10"}
    assert (
        parents("train_resnet18") == {"prepare_pvf10_grouped"} == parents("train_vit")
    )
    assert parents("evaluate_resnet18") == {"train_resnet18", "prepare_pvf10_grouped"}
    assert parents("evaluate_vit") == {"train_vit", "prepare_pvf10_grouped"}
    assert "train_panel" in parents("evaluate_panel") and "clean_yolo" in parents(
        "evaluate_panel"
    )
    assert {"train_defect", "clean_yolo"} <= parents("evaluate_defect")
    assert {n for n, s in STAGES.items() if n.startswith("train_")} == {
        n for n, s in STAGES.items() if s.get("frozen")
    }


def test_stage_commands_scripts_and_params_exist():
    declared = yaml.safe_load((ROOT / "params.yaml").read_text(encoding="utf-8"))
    for name, stage in STAGES.items():
        module = re.search(r"-m (\S+)", stage["cmd"]).group(1)
        assert (ROOT / (module.replace(".", "/") + ".py")).is_file(), name
        for key in stage.get("params", []):
            node = declared
            for part in key.split("."):
                assert part in node, (name, key)
                node = node[part]


def test_lock_file_covers_every_stage_and_matches_checkpoints():
    lock_path = ROOT / "dvc.lock"
    if not lock_path.is_file():
        pytest.skip("dvc.lock not generated in this checkout")
    lock = yaml.safe_load(lock_path.read_text(encoding="utf-8"))["stages"]
    assert set(lock) == set(STAGES)
    for stage in lock.values():
        assert all(item.get("md5") for item in stage["deps"])
    for entry in registry.MODELS.values():
        checkpoint = ROOT / entry[1]
        recorded = registry.checkpoint_md5(entry[1])
        assert recorded, entry[1]
        if checkpoint.is_file():
            assert hashlib.md5(checkpoint.read_bytes()).hexdigest() == recorded


def _seed_store(tmp_path, versions=2, monkeypatch=None):
    mlflow = pytest.importorskip("mlflow")
    MlflowClient = mlflow.MlflowClient
    if monkeypatch is not None:
        monkeypatch.setattr(
            serving, "ROOT", tmp_path
        )  # checkpoints are verified relative to the project root
    uri = f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}"
    mlflow.set_tracking_uri(uri)
    client = MlflowClient(tracking_uri=uri, registry_uri=uri)
    exp = client.create_experiment("t", artifact_location=(tmp_path / "art").as_uri())
    name = "SolarVision-ResNet18-PVF10"
    client.create_registered_model(name)
    runs = []
    for index in range(versions):
        checkpoint = tmp_path / f"ckpt{index}.pth"
        checkpoint.write_bytes(b"weights-%d" % index)
        run = client.create_run(exp)
        client.log_metric(run.info.run_id, "test_macro_f1", 0.8 + index / 10)
        client.set_tag(run.info.run_id, "checkpoint.path", checkpoint.name)
        client.set_tag(run.info.run_id, "checkpoint.md5", serving.file_md5(checkpoint))
        client.set_terminated(run.info.run_id)
        client.create_model_version(
            name, source=(tmp_path / "art").as_uri(), run_id=run.info.run_id
        )
        runs.append(run.info.run_id)
    return uri, client, name, runs


def test_registry_promote_rollback_and_gating(tmp_path, capsys, monkeypatch):
    uri, client, name, runs = _seed_store(tmp_path, monkeypatch=monkeypatch)
    run_cli = lambda *argv: registry.main(["--uri", uri, *argv])  # noqa: E731
    assert run_cli("promote", name, "1") == 0
    assert (
        run_cli("promote", name, "2", "--min-metric", "0.95") == 1
    )  # 0.9 < 0.95 -> refused
    assert client.get_registered_model(name).aliases == {"champion": 1}
    assert run_cli("promote", name, "2", "--min-metric", "0.85") == 0
    assert client.get_registered_model(name).aliases == {"champion": 2}
    assert run_cli("rollback", name) == 0
    assert client.get_registered_model(name).aliases == {"champion": 1}
    assert run_cli("rollback", name) == 1  # history exhausted
    assert run_cli("resolve", name) == 0
    assert runs[0] in capsys.readouterr().out


def test_registry_refuses_version_without_evaluation_metric(tmp_path, monkeypatch):
    uri, client, name, _ = _seed_store(tmp_path, versions=0, monkeypatch=monkeypatch)
    run = client.create_run(
        client.create_experiment("e", artifact_location=(tmp_path / "a").as_uri())
    )
    client.set_terminated(run.info.run_id)
    client.create_model_version(
        name, source=(tmp_path / "a").as_uri(), run_id=run.info.run_id
    )
    assert registry.main(["--uri", uri, "promote", name, "1"]) == 1
    assert client.get_registered_model(name).aliases == {}


@pytest.fixture
def real_store_copy(tmp_path):
    source = ROOT / "mlflow.db"
    if not source.is_file():
        pytest.skip("local mlflow.db not available")
    shutil.copy2(
        source, tmp_path / "mlflow.db"
    )  # never touch the real registry in tests
    return tmp_path


def test_historical_experiments_runs_and_models_are_preserved(real_store_copy):
    MlflowClient = pytest.importorskip("mlflow").MlflowClient
    uri = f"sqlite:///{(real_store_copy / 'mlflow.db').as_posix()}"
    client = MlflowClient(tracking_uri=uri, registry_uri=uri)
    names = {e.name for e in client.search_experiments()}
    assert {"SolarVision-PVF10-Classification", "SolarVision-YOLO-Detection"} <= names
    exp_ids = [
        e.experiment_id for e in client.search_experiments() if e.name != "Default"
    ]
    assert len(client.search_runs(exp_ids)) == 6
    assert {m.name for m in client.search_registered_models()} == set(registry.MODELS)
    for name in registry.MODELS:
        (version,) = client.search_model_versions(f"name='{name}'")
        assert client.get_run(version.run_id).info.status == "FINISHED"


def test_sync_evidence_adds_only_real_report_metrics_and_dashboard_agrees(
    real_store_copy,
):
    MlflowClient = pytest.importorskip("mlflow").MlflowClient
    uri = f"sqlite:///{(real_store_copy / 'mlflow.db').as_posix()}"
    assert registry.main(["--uri", uri, "sync-evidence"]) == 0
    assert registry.main(["--uri", uri, "sync-evidence"]) == 0  # idempotent
    client = MlflowClient(tracking_uri=uri, registry_uri=uri)
    for name, (report, _) in registry.MODELS.items():
        if not (ROOT / report).is_file():
            continue
        (version,) = client.search_model_versions(f"name='{name}'")
        metrics = client.get_run(version.run_id).data.metrics
        assert metrics == registry.report_metrics(name)  # exactly the report values
    assert registry.main(["--uri", uri, "verify"]) == 0
    assert (
        registry.main(["--uri", uri, "promote", "SolarVision-ResNet18-PVF10", "1"]) == 0
    )
    dashboard = _mlflow(real_store_copy)  # MLOps Center reads the same store
    assert dashboard["status"] == "available"
    by_model = {row["name"]: row for row in dashboard["registry"]}
    assert by_model["SolarVision-ResNet18-PVF10"]["aliases"] == ["champion"]
    assert {row["run_id"] for row in dashboard["registry"]} == {
        v.run_id
        for name in registry.MODELS
        for v in client.search_model_versions(f"name='{name}'")
    }


def test_promotion_is_refused_when_checkpoint_changed_and_require_better_is_enforced(
    tmp_path, monkeypatch
):
    uri, client, name, _ = _seed_store(tmp_path, monkeypatch=monkeypatch)
    assert registry.main(["--uri", uri, "promote", name, "2"]) == 0
    assert (
        registry.main(["--uri", uri, "promote", name, "1", "--require-better"]) == 1
    )  # 0.8 is not better than 0.9
    (tmp_path / "ckpt0.pth").write_bytes(b"tampered")
    assert (
        registry.main(["--uri", uri, "promote", name, "1"]) == 1
    )  # md5 no longer matches the registry
    assert client.get_registered_model(name).aliases == {"champion": 2}


def test_register_candidate_never_sets_alias_and_trace_detects_drift(
    tmp_path, monkeypatch
):
    uri, client, name, runs = _seed_store(tmp_path, versions=1, monkeypatch=monkeypatch)
    monkeypatch.setattr(registry, "ROOT", tmp_path)
    assert registry.main(["--uri", uri, "promote", name, "1"]) == 0
    candidate = tmp_path / "candidates" / "c1" / "ckpt.pth"
    candidate.parent.mkdir(parents=True)
    candidate.write_bytes(b"new weights")
    manifest = candidate.parent / "manifest.json"

    def write_manifest(md5):
        manifest.write_text(
            json.dumps({"checkpoint": "candidates/c1/ckpt.pth", "checkpoint_md5": md5})
        )

    write_manifest(serving.file_md5(candidate))
    report = tmp_path / "report.json"
    report.write_text('{"macro_f1": 0.95}')
    run = client.create_run(client.search_experiments()[-1].experiment_id)
    client.set_terminated(run.info.run_id)
    assert (
        registry.main(
            [
                "--uri",
                uri,
                "register-candidate",
                name,
                "--run-id",
                run.info.run_id,
                "--checkpoint",
                str(candidate),
                "--report",
                "report.json",
            ]
        )
        == 0
    )
    assert client.get_registered_model(name).aliases == {
        "champion": 1
    }  # promotion is a separate, gated step
    assert client.get_run(run.info.run_id).data.metrics["test_macro_f1"] == 0.95
    assert (
        client.get_run(run.info.run_id).data.tags["evidence.origin"]
        == "post_training_test_evaluation"
    )
    assert registry.main(["--uri", uri, "promote", name, "2", "--require-better"]) == 0
    # The promoted candidate (no dvc.lock entry, md5 unlike the historical one) resolves for serving...
    monkeypatch.setattr(serving, "SERVED", {"classifier": name})
    resolved = serving.resolve_champions(uri)["classifier"]
    assert resolved["path"] == candidate and resolved["version"] == "2"
    # ...but only while its own manifest agrees with the file.
    write_manifest("0" * 32)
    with pytest.raises(RuntimeError, match="manifest"):
        serving.resolve_champions(uri)


def test_serving_only_activates_verified_champion_checkpoints(tmp_path, monkeypatch):
    uri, client, name, _ = _seed_store(tmp_path, versions=1, monkeypatch=monkeypatch)
    monkeypatch.setattr(serving, "SERVED", {"classifier": name})
    with pytest.raises(RuntimeError, match="alias"):
        serving.resolve_champions(uri)  # no champion yet
    assert registry.main(["--uri", uri, "promote", name, "1"]) == 0
    assert (
        serving.resolve_champions(uri)["classifier"]["path"] == tmp_path / "ckpt0.pth"
    )
    (tmp_path / "ckpt0.pth").write_bytes(b"corrupted")
    with pytest.raises(RuntimeError, match="md5 mismatch"):
        serving.resolve_champions(uri)
    monkeypatch.delenv("SOLARVISION_MODEL_SOURCE", raising=False)
    assert (
        serving.serving_paths() is None
    )  # default API behaviour keeps the historical paths


def test_candidate_profile_cannot_touch_historical_artifacts(monkeypatch):
    monkeypatch.setenv("SOLARVISION_CANDIDATE_ID", "ct-1")
    cfg = params.load("candidate")
    assert (
        cfg["paths"]["classification_models"] == "candidates/ct-1/models/classification"
    )
    assert cfg["detection"]["panel"]["best"].startswith("candidates/ct-1/")
    monkeypatch.setenv(
        "SOLARVISION_OVERRIDES",
        '{"detection": {"defect": {"best": "runs/solarvision/defect_detection_full-2/weights/best.pt"}}}',
    )
    with pytest.raises(PermissionError):
        params.load("candidate")
    monkeypatch.delenv("SOLARVISION_OVERRIDES")
    monkeypatch.setenv("SOLARVISION_CANDIDATE_ID", "../escape")
    with pytest.raises(ValueError):
        params.load("candidate")


def test_full_profile_refuses_to_overwrite_existing_checkpoint(tmp_path, monkeypatch):
    existing = tmp_path / "best.pth"
    existing.write_bytes(b"x")
    monkeypatch.setenv("SOLARVISION_PROFILE", "full")
    monkeypatch.delenv("SOLARVISION_ALLOW_HISTORICAL_OVERWRITE", raising=False)
    with pytest.raises(SystemExit):
        tracking.guard_output(existing)
    monkeypatch.setenv("SOLARVISION_ALLOW_HISTORICAL_OVERWRITE", "1")
    tracking.guard_output(existing)


def test_pipeline_has_extraction_and_onnx_stages_and_lock_matches_historical_checkpoints():
    assert {
        "extract_pvf10",
        "export_onnx_resnet18",
        "export_onnx_panel",
        "export_onnx_defect",
    } <= set(STAGES)
    assert STAGES["prepare_pvf10"]["deps"][-1].startswith("data/interim/pvf10/")
    assert any(
        "interim/pvf10" in (o if isinstance(o, str) else next(iter(o)))
        for o in STAGES["extract_pvf10"]["outs"]
    )
    for stage in ("train_resnet18", "train_vit", "train_panel", "train_defect"):
        assert STAGES[stage]["frozen"] is True


def test_dashboard_reads_the_registry_copy_named_by_env(real_store_copy, tmp_path, monkeypatch):
    """Kubernetes: the API image never packages mlflow.db; SOLARVISION_MLFLOW_DB points at a read-only registry copy."""
    registry_copy = tmp_path / "registry.db"
    registry_copy.write_bytes((real_store_copy / "mlflow.db").read_bytes())
    empty_root = tmp_path / "empty-root"
    empty_root.mkdir()
    assert _mlflow(empty_root)["status"] == "not_configured"
    monkeypatch.setenv("SOLARVISION_MLFLOW_DB", str(registry_copy))
    assert _mlflow(empty_root)["status"] == "available"
