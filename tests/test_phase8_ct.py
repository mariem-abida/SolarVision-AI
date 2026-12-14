"""Unit tests of the Continuous Training control plane (ledger, de-duplication, gates, fingerprints, sandbox registry).

They never train, never touch the scientific registry and keep all state in ``tmp_path``. The real end-to-end
CT proof (Prefect server, real training, real FastAPI) is scripts/verify_cicd.py.
"""

import sqlite3

import pytest

pytest.importorskip("yaml")

from src.mlops import sandbox  # noqa: E402
from src.orchestration import ct  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARVISION_STATE_DIR", str(tmp_path / "state"))
    return tmp_path


POLICY = ct.load_policy()


def event(trigger="new_data", model="resnet18", profile="smoke", payload=None):
    return {"trigger": trigger, "model": model, "profile": profile, "payload": payload or {}}


def test_same_event_delivered_twice_is_recorded_once():
    first = ct.submit_event("manual", "resnet18", "smoke", event_id="evt-1", reason="test")
    second = ct.submit_event("manual", "resnet18", "smoke", event_id="evt-1", reason="test")
    assert first["status"] == "accepted" and second["status"] == "duplicate"
    summary = ct.summary()
    assert len(summary["events"]) == 1 and summary["duplicates"] == 1


def test_derived_event_id_is_stable_for_same_data_version():
    a = ct.derive_event_id("new_data", "resnet18", "smoke", "tree:abc")
    assert a == ct.derive_event_id("new_data", "resnet18", "smoke", "tree:abc")
    assert a != ct.derive_event_id("new_data", "resnet18", "smoke", "tree:def")


def test_unattributed_drift_signals_are_refused_but_synthetic_ones_are_traced():
    refused = ct.submit_event("drift_signal", "resnet18", "smoke", event_id="d1")
    assert refused["status"] == "rejected" and "monitoring pipeline" in refused["detail"]
    accepted = ct.submit_event("drift_signal", "resnet18", "smoke", event_id="d2", synthetic=True, source="phase8-test-signal")
    assert accepted["status"] == "accepted"
    rows = {row["event_id"]: row for row in ct.summary()["events"]}
    assert rows["d2"]["synthetic"] == 1 and rows["d2"]["source"] == "phase8-test-signal"
    assert ct.submit_event("nonsense", "resnet18", "smoke")["status"] == "rejected"


def test_new_data_gate_needs_a_new_data_version():
    key = ct.idempotency_key("resnet18", "smoke", "fp1", {})
    assert ct.check_gates(event(), "fp1", key, POLICY)["proceed"] is True
    ct.remember_fingerprint("resnet18", "smoke", "fp1")
    gate = ct.check_gates(event(), "fp1", key, POLICY)
    assert gate["proceed"] is False and gate["outcome"] == "no_new_data"
    assert ct.check_gates(event(), "fp2", ct.idempotency_key("resnet18", "smoke", "fp2", {}), POLICY)["proceed"] is True
    assert ct.check_gates(event(), None, key, POLICY)["outcome"] == "data_unavailable"


def test_identical_training_is_not_repeated_but_a_failed_one_may_be_retried():
    key = ct.idempotency_key("resnet18", "smoke", "fp1", {"epochs": 1})
    assert ct.begin_training(key, "resnet18", "smoke", "run-1", "e1", "fp1") is True
    assert ct.begin_training(key, "resnet18", "smoke", "run-2", "e2", "fp1") is False  # concurrent duplicate
    assert ct.check_gates(event("manual"), "fp1", key, POLICY, override_cooldown=True)["outcome"] == "already_running"
    ct.finish_training(key, "completed")
    assert ct.check_gates(event("manual"), "fp1", key, POLICY, override_cooldown=True)["outcome"] == "identical_training"
    other = ct.idempotency_key("resnet18", "smoke", "fp1", {"epochs": 2})
    assert ct.begin_training(other, "resnet18", "smoke", "run-3", "e3", "fp1")
    ct.finish_training(other, "failed")
    assert ct.check_gates(event("manual"), "fp1", other, POLICY, override_cooldown=True)["proceed"] is True
    assert ct.begin_training(other, "resnet18", "smoke", "run-4", "e4", "fp1") is True


def test_cooldown_blocks_a_new_training_unless_explicitly_overridden():
    ct.begin_training("k1", "resnet18", "smoke", "run-1", "e1", "fp1")
    ct.finish_training("k1", "completed")
    fresh = ct.idempotency_key("resnet18", "smoke", "fp9", {})
    gate = ct.check_gates(event("manual"), "fp9", fresh, POLICY)
    assert gate["proceed"] is False and gate["outcome"] == "cooldown"
    assert ct.check_gates(event("manual"), "fp9", fresh, POLICY, override_cooldown=True)["proceed"] is True
    far_future = ct.check_gates(event("manual"), "fp9", fresh, POLICY, now=10**11)
    assert far_future["proceed"] is True
    assert ct.check_gates(event("manual", model="vit"), "fp9", fresh, POLICY)["proceed"] is True  # per-model cooldown


def test_performance_degradation_needs_a_real_drop():
    key = ct.idempotency_key("resnet18", "smoke", "fp", {})
    small = event("performance_degradation", payload={"metric": "test_macro_f1", "baseline": 0.85, "value": 0.84})
    big = event("performance_degradation", payload={"metric": "test_macro_f1", "baseline": 0.85, "value": 0.70})
    assert ct.check_gates(small, "fp", key, POLICY)["outcome"] == "no_degradation"
    assert ct.check_gates(big, "fp", key, POLICY)["proceed"] is True


def test_tree_fingerprint_changes_with_content(tmp_path):
    data = tmp_path / "data"
    (data / "test").mkdir(parents=True)
    (data / "test" / "a.bin").write_bytes(b"one")
    first = ct.tree_fingerprint(data)
    assert first == ct.tree_fingerprint(data)
    (data / "test" / "a.bin").write_bytes(b"two")
    assert ct.tree_fingerprint(data) != first
    assert ct.tree_fingerprint(tmp_path / "missing") is None
    assert ct.find_sample_image(data) is None
    (data / "test" / "b.png").write_bytes(b"x")
    assert ct.find_sample_image(data).name == "b.png"


def test_dvc_lock_fingerprint_of_the_real_grouped_dataset_is_stable():
    first = ct.dvc_lock_fingerprint("prepare_pvf10_grouped")
    assert first is None or first == ct.dvc_lock_fingerprint("prepare_pvf10_grouped")
    assert ct.dvc_lock_fingerprint("no_such_stage") is None


def test_registry_copy_never_modifies_the_source_and_repoints_artifacts(tmp_path):
    source = tmp_path / "source.db"
    with sqlite3.connect(source) as db:
        db.execute("create table experiments(experiment_id integer, artifact_location text)")
        db.execute("insert into experiments values(1, 'file:///real/mlruns/1')")
    before = source.read_bytes()
    uri, artifacts = sandbox.registry_copy(tmp_path / "copy", source=source)
    assert source.read_bytes() == before
    copy = tmp_path / "copy" / "registry.db"
    assert uri.endswith("registry.db")
    location = sqlite3.connect(copy).execute("select artifact_location from experiments").fetchone()[0]
    assert location.startswith(artifacts.as_uri())
    with pytest.raises(FileExistsError):
        sandbox.registry_copy(tmp_path / "copy", source=source)


# ------------------------------------------------------------------------------------- phase 9: scopes and drift gates
def monitoring_payload(**extra):
    return {"source": "monitoring", "confirmed": True, "labeled_samples": 80, **extra}


def test_scope_is_derived_and_test_events_never_mix_with_real_ones():
    assert ct.resolve_scope() == "real"
    assert ct.resolve_scope(synthetic=True) == "test"
    assert ct.resolve_scope(overrides={"paths": {"mlflow_uri": "sqlite:///tmp.db"}}) == "test"
    ct.submit_event("manual", "resnet18", "smoke", event_id="r1")
    ct.submit_event("manual", "resnet18", "smoke", event_id="t1", scope="test")
    summary = ct.summary(scope="real")
    assert [e["event_id"] for e in summary["events"]] == ["r1"] and summary["counts"] == {"real": 1, "test": 1}
    ct.remember_fingerprint("resnet18", "smoke", "fp-test", scope="test")
    assert ct.last_fingerprint("resnet18", "smoke") is None and ct.last_fingerprint("resnet18", "smoke", "test") == "fp-test"


def test_legacy_ledger_is_migrated_without_loss_and_reclassification_is_audited(tmp_path, monkeypatch):
    folder = tmp_path / "state" / "ct"
    folder.mkdir(parents=True)
    legacy = sqlite3.connect(folder / "ct.sqlite3")
    legacy.executescript("""
    create table events(event_id text primary key, received_at real, trigger text, model text, profile text, source text, synthetic integer,
      reason text, payload text, status text, outcome text, detail text, run_id text, flow_run_id text, idem_key text, finished_at real);
    create table event_log(id integer primary key autoincrement, event_id text, at real, status text, detail text);
    create table trainings(idem_key text primary key, model text, profile text, run_id text, event_id text, fingerprint text, started_at real, finished_at real, status text);
    create table data_state(model text, profile text, fingerprint text, updated_at real, primary key(model, profile));
    insert into events(event_id, received_at, trigger, model, profile, status) values('old-1', 1, 'new_data', 'resnet18', 'full', 'completed');
    insert into trainings values('k', 'resnet18', 'full', 'run', 'old-1', 'fp', 1, 2, 'completed');
    insert into data_state values('resnet18', 'full', 'fp', 1);
    """)
    legacy.commit()
    legacy.close()
    assert ct.summary()["events"][0]["scope"] == "real" and ct.last_fingerprint("resnet18", "full") == "fp"  # nothing lost
    assert ct.reclassify(["old-1"], "test", "phase 8 validation event") == ["old-1"]
    assert ct.reclassify(["old-1"], "test", "again") == []  # idempotent
    assert ct.move_data_state("resnet18", "full", "test") is True
    assert ct.last_fingerprint("resnet18", "full") is None and ct.last_fingerprint("resnet18", "full", "test") == "fp"
    assert ct.summary(scope="real")["events"] == [] and ct.summary(scope="test")["events"][0]["event_id"] == "old-1"
    with ct.closing(ct.connect()) as conn:
        assert conn.execute("select count(*) from event_log where status='reclassified'").fetchone()[0] == 1
        assert conn.execute("select count(*) from data_state_legacy_phase8").fetchone()[0] == 1  # the legacy table is kept


def test_monitoring_drift_is_accepted_but_never_trains_without_labels_or_new_data():
    assert ct.submit_event("drift_signal", "resnet18", "full", event_id="m1", payload=monitoring_payload())["status"] == "accepted"
    assert ct.submit_event("drift_signal", "resnet18", "full", event_id="m2", payload={"confirmed": True})["status"] == "rejected"  # no monitoring source
    base = {"trigger": "drift_signal", "model": "resnet18", "profile": "full", "synthetic": False}
    gate = lambda payload, fp="fp-new": ct.check_gates({**base, "payload": payload}, fp, "k", POLICY)  # noqa: E731
    assert gate(monitoring_payload(confirmed=False))["outcome"] == "drift_not_confirmed"
    assert gate(monitoring_payload(labeled_samples=0))["outcome"] == "drift_without_labels"
    assert gate(monitoring_payload(labeled_samples=49))["outcome"] == "drift_without_labels"
    assert gate(monitoring_payload(), fp=None)["outcome"] == "data_unavailable"
    ct.remember_fingerprint("resnet18", "full", "fp-used")
    assert gate(monitoring_payload(), fp="fp-used")["outcome"] == "no_new_data"
    assert gate(monitoring_payload(), fp="fp-new")["proceed"] is True
