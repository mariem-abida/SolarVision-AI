"""Unit tests of the local CI/CD tooling: release identity, CI gate, overlays, manifests, /version, CT deployments.

No Docker, no cluster, no network: those real proofs are scripts/verify_cicd.py.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from src.mlops import release

ROOT = Path(__file__).resolve().parents[1]


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def isolated_deploy_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARVISION_DEPLOY_DIR", str(tmp_path / ".deploy"))
    return tmp_path


def test_release_identity_is_commit_based_and_stable():
    first = release.worktree_identity()
    assert first == release.worktree_identity()
    assert first["version"].startswith(first["git_sha"])
    assert first["version"] == (f"{first['git_sha']}-wip{first['worktree_hash']}" if first["dirty"] else first["git_sha"])


def test_ci_gate_requires_a_passed_run_for_exactly_the_current_sources():
    identity = {"version": "abc-wip1", "git_sha": "abc", "dirty": True, "worktree_hash": "1"}
    assert release.ci_gate(identity)[0] is False  # nothing recorded
    release.write_json(release.deploy_dir() / "ci-last.json", {"status": "failed", "version": "abc-wip1", "stages": [{"name": "backend", "ok": False}]})
    ok, reason = release.ci_gate(identity)
    assert ok is False and "backend" in reason
    release.write_json(release.deploy_dir() / "ci-last.json", {"status": "partial-passed", "version": "abc-wip1", "stages": []})
    assert release.ci_gate(identity)[0] is False  # a partial run never opens the gate
    release.write_json(release.deploy_dir() / "ci-last.json", {"status": "passed", "version": "abc-wip0", "stages": []})
    assert release.ci_gate(identity)[0] is False  # sources changed after CI
    release.write_json(release.deploy_dir() / "ci-last.json", {"status": "passed", "version": "abc-wip1", "stages": []})
    assert release.ci_gate(identity)[0] is True


def test_history_is_append_only_and_readable():
    release.append_history({"action": "deploy", "env": "staging", "version": "v1", "status": "deployed"})
    release.append_history({"action": "deploy", "env": "staging", "version": "v2", "status": "rolled_back"})
    rows = release.read_history()
    assert [r["version"] for r in rows] == ["v1", "v2"] and all("at" in r for r in rows)


def test_overlay_pins_exact_tags_and_identity_variables(tmp_path):
    deploy = load_script("cd_deploy")
    manifest = {"version": "abc123", "git_sha": "abc123", "images": {"api": {"tag": "solarvision-api:abc123"}, "frontend": {"tag": "solarvision-frontend:abc123"}}}
    folder = deploy.overlay("staging", "solarvision-staging", manifest)
    document = json.loads((folder / "kustomization.yaml").read_text())
    assert document["namespace"] == "solarvision-staging"
    assert {i["name"]: i["newTag"] for i in document["images"]} == {"solarvision-api": "abc123", "solarvision-frontend": "abc123"}
    patch = json.loads(document["patches"][0]["patch"])
    assert {op["value"]["name"] for op in patch if op["path"].endswith("env/-")} == {"SOLARVISION_APP_VERSION", "SOLARVISION_GIT_SHA", "SOLARVISION_ENVIRONMENT"}


def test_production_namespace_is_protected_from_teardown_and_unconfirmed_changes(monkeypatch):
    deploy = load_script("cd_deploy")
    for argv in (["cd_deploy.py", "teardown", "--namespace", "solarvision"], ["cd_deploy.py", "teardown", "--namespace", "kube-system"],
                 ["cd_deploy.py", "deploy", "--env", "production"], ["cd_deploy.py", "rollback", "--env", "production"]):
        monkeypatch.setattr(sys, "argv", argv)
        with pytest.raises(SystemExit) as stop:
            deploy.main()
        assert "REFUSED" in str(stop.value)


def test_promotion_requires_a_successful_staging_deployment_of_the_same_version(tmp_path):
    deploy = load_script("cd_deploy")
    manifest = tmp_path / "images.json"
    release.write_json(manifest, {"version": "v9", "git_sha": "v9", "images": {"api": {"tag": "solarvision-api:v9", "id": "sha256:1"}}})
    with pytest.raises(SystemExit) as stop:
        deploy.promote(str(manifest), "solarvision-prodtest", False, 60, False)
    assert "no successful, smoke-tested staging deployment" in str(stop.value)
    release.append_history({"action": "deploy", "env": "staging", "version": "v9", "status": "rolled_back", "images": {"api": "sha256:1"}})
    with pytest.raises(SystemExit):
        deploy.promote(str(manifest), "solarvision-prodtest", False, 60, False)  # a rolled-back staging release is not promotable


def test_dockerfile_and_manifests_carry_the_release_identity():
    assert "SOLARVISION_APP_VERSION" in (ROOT / "Dockerfile").read_text()
    assert "org.opencontainers.image.revision" in (ROOT / "frontend" / "Dockerfile").read_text()
    for env in ("staging", "production"):
        assert (ROOT / "kubernetes" / "overlays" / env / "kustomization.yaml").is_file()


def test_ci_workflows_cover_every_required_check_and_never_publish_by_default():
    yaml = pytest.importorskip("yaml")
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    assert {"code-quality", "api-tests", "frontend", "mlops-tests", "orchestration-integration", "manifests", "docker-build"} <= set(ci["jobs"])
    assert ci["permissions"] == {"contents": "read"}
    cd = yaml.safe_load((ROOT / ".github/workflows/cd.yml").read_text())
    trigger = cd.get("on") or cd.get(True)
    assert list(trigger) == ["workflow_dispatch"] and trigger["workflow_dispatch"]["inputs"]["publish"]["default"] is False
    publish_step = next(s for s in cd["jobs"]["build-verify-publish"]["steps"] if "GHCR" in s["name"])
    assert publish_step["if"] == "${{ inputs.publish }}"


def test_version_endpoint_reports_the_deployed_identity(monkeypatch):
    from fastapi.testclient import TestClient

    from src.api import main as api

    monkeypatch.setenv("SOLARVISION_APP_VERSION", "abc123")
    monkeypatch.setenv("SOLARVISION_GIT_SHA", "abc")
    monkeypatch.setenv("SOLARVISION_ENVIRONMENT", "staging")
    monkeypatch.delenv("SOLARVISION_MODEL_SOURCE", raising=False)
    body = TestClient(api.app).get("/version").json()
    assert body["app_version"] == "abc123" and body["environment"] == "staging" and body["model_source"] == "local"
    assert set(body["models"]) == {"panel", "defect", "classifier"}


def test_ct_deployments_exist_and_their_schedules_stay_off():
    pytest.importorskip("prefect")
    from src.orchestration import deployments

    assert deployments.DEPLOYMENTS["ct-new-data-watch"][3] is False
    assert deployments.DEPLOYMENTS["continuous-training"][2] is None
    assert {"controlled-retraining", "ct-new-data-watch"} <= deployments.INACTIVE_ALWAYS
