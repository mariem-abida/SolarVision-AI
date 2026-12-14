"""Continuous Training control plane: trigger ledger, de-duplication, gates, data fingerprints, serving checks.

Pure Python (no Prefect import) so it is unit-testable. The Prefect flow in ``ct_flows.py`` only sequences it.
State lives in ``<state_dir>/ct/ct.sqlite3``: ``events`` (one row per trigger, unique ``event_id``),
``event_log`` (every status change and every duplicate delivery), ``trainings`` (unique idempotency key per
model/profile/data/hyper-parameters) and ``data_state`` (data fingerprint of the last started training).
"""

import hashlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import closing
from pathlib import Path

import yaml

from src.orchestration.core import state_dir

ROOT = Path(__file__).resolve().parents[2]
POLICY_PATH = ROOT / "configs" / "ct_policy.yaml"
TRIGGERS = ("new_data", "manual", "schedule", "performance_degradation", "drift_signal")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}
SCOPES = ("real", "test")
SCHEMA = """
create table if not exists events(event_id text primary key, received_at real, trigger text, model text, profile text,
  source text, synthetic integer, reason text, payload text, status text, outcome text, detail text, run_id text,
  flow_run_id text, idem_key text, finished_at real, scope text not null default 'real');
create table if not exists event_log(id integer primary key autoincrement, event_id text, at real, status text, detail text);
create table if not exists trainings(idem_key text primary key, model text, profile text, run_id text, event_id text,
  fingerprint text, started_at real, finished_at real, status text, scope text not null default 'real');
create table if not exists data_state(scope text not null default 'real', model text, profile text, fingerprint text, updated_at real,
  primary key(scope, model, profile));
"""


def _columns(conn, table):
    return [row[1] for row in conn.execute(f"pragma table_info({table})")]


def _migrate(conn):
    """Phase 9: every row belongs to a scope ('real' or 'test'). Legacy rows are kept (never deleted); they default to
    'real' until explicitly reclassified with ``reclassify`` (an audited operation)."""
    for table in ("events", "trainings"):
        if "scope" not in _columns(conn, table):
            conn.execute(f"alter table {table} add column scope text not null default 'real'")
    if "scope" not in _columns(conn, "data_state"):
        conn.execute("alter table data_state rename to data_state_legacy_phase8")
        conn.executescript(SCHEMA)
        conn.execute("insert into data_state(scope, model, profile, fingerprint, updated_at) "
                     "select 'real', model, profile, fingerprint, updated_at from data_state_legacy_phase8")


def load_policy(path=None):
    return yaml.safe_load(Path(path or POLICY_PATH).read_text(encoding="utf-8"))


def connect():
    folder = state_dir() / "ct"
    folder.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(folder / "ct.sqlite3", timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _log(conn, event_id, status, detail=""):
    conn.execute("insert into event_log(event_id, at, status, detail) values(?,?,?,?)", (event_id, time.time(), status, str(detail)[:2000]))


# ----------------------------------------------------------------------------------------------- events
def derive_event_id(trigger, model, profile, fingerprint=None, payload=None):
    """Deterministic id for signals that describe a state (same data version => same event)."""
    raw = json.dumps([trigger, model, profile, fingerprint, payload], sort_keys=True, default=str)
    return f"{trigger}-{hashlib.sha256(raw.encode()).hexdigest()[:16]}"


def resolve_scope(synthetic=False, overrides=None, explicit=None):
    """'test' for synthetic signals, for runs that target a temporary registry (overrides.paths.mlflow_uri) and when
    SOLARVISION_CT_SCOPE=test; 'real' otherwise. Test events are kept as execution proof but never mix with real ones."""
    scope = explicit or os.getenv("SOLARVISION_CT_SCOPE")
    if scope:
        if scope not in SCOPES:
            raise ValueError(f"scope must be one of {SCOPES}")
        return scope
    if synthetic or ((overrides or {}).get("paths") or {}).get("mlflow_uri"):
        return "test"
    return "real"


def submit_event(trigger, model, profile, event_id=None, reason="", payload=None, synthetic=False, source="api", policy=None, scope=None):
    """Record a trigger. Returns {status: accepted|duplicate|rejected, event_id, ...}. Delivering the same
    ``event_id`` twice never starts a second training: the second delivery is only logged."""
    policy = policy or load_policy()
    event_id = event_id or f"{trigger}-{uuid.uuid4().hex[:12]}"
    with closing(connect()) as conn:
        problem = None
        if trigger not in TRIGGERS:
            problem = f"unknown trigger {trigger!r}"
        elif trigger == "drift_signal" and not synthetic and not (
            (payload or {}).get("source") == "monitoring" and not policy["drift_signal"].get("synthetic_only", True)
        ):
            problem = "drift signals are accepted only from the monitoring pipeline (payload.source='monitoring') or as explicit synthetic test signals"
        status = "rejected" if problem else "received"
        try:
            conn.execute(
                "insert into events(event_id, received_at, trigger, model, profile, source, synthetic, reason, payload, status, outcome, detail, scope)"
                " values(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (event_id, time.time(), trigger, model, profile, source, int(bool(synthetic)), reason, json.dumps(payload or {}, default=str),
                 status, "rejected" if problem else None, problem, resolve_scope(synthetic, explicit=scope)),
            )
        except sqlite3.IntegrityError:
            first = conn.execute("select status, outcome, run_id from events where event_id=?", (event_id,)).fetchone()
            _log(conn, event_id, "duplicate_delivery", f"first status={first['status']} outcome={first['outcome']}")
            return {"status": "duplicate", "event_id": event_id, "first_status": first["status"], "first_outcome": first["outcome"], "run_id": first["run_id"]}
        _log(conn, event_id, status, problem or reason)
    return {"status": "rejected" if problem else "accepted", "event_id": event_id, "detail": problem}


def update_event(event_id, status=None, outcome=None, detail=None, **fields):
    allowed = {"run_id", "flow_run_id", "idem_key"}
    with closing(connect()) as conn:
        sets, values = [], []
        for key, value in (("status", status), ("outcome", outcome), ("detail", None if detail is None else str(detail)[:4000])):
            if value is not None:
                sets.append(f"{key}=?")
                values.append(value)
        for key, value in fields.items():
            if key in allowed:
                sets.append(f"{key}=?")
                values.append(value)
        if status in ("completed", "failed", "skipped", "rejected"):
            sets.append("finished_at=?")
            values.append(time.time())
        conn.execute(f"update events set {', '.join(sets)} where event_id=?", (*values, event_id))
        _log(conn, event_id, status or "update", f"{outcome or ''} {detail or ''}".strip())


# ----------------------------------------------------------------------------------------- fingerprints
def tree_fingerprint(path, max_hashed_files=3000):
    """Content hash of a directory (size-only above ``max_hashed_files`` files); None if it does not exist."""
    root = Path(path)
    if not root.is_dir():
        return None
    files = sorted(f for f in root.rglob("*") if f.is_file())
    digest = hashlib.sha256()
    for item in files:
        digest.update(f"{item.relative_to(root).as_posix()}\0{item.stat().st_size}\0".encode())
        if len(files) <= max_hashed_files:
            with open(item, "rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
    return f"tree:{digest.hexdigest()[:32]}:{len(files)}"


def dvc_lock_fingerprint(stage):
    try:
        lock = yaml.safe_load((ROOT / "dvc.lock").read_text(encoding="utf-8"))
        outs = lock["stages"][stage]["outs"]
    except (OSError, KeyError, TypeError, ValueError):
        return None
    return "dvc:" + hashlib.sha256(",".join(f"{o['path']}={o['md5']}" for o in outs).encode()).hexdigest()[:32]


def data_fingerprint(model, cfg):
    """Version of the data a training of ``model`` would use.

    Real data (and the smoke profile, whose tiny dataset is re-sampled from the real data at every run) are identified
    by the DVC lock hash; any other directory (test data, CI synthetic data) by a content hash of the tree."""
    if model in ("resnet18", "vit"):
        configured = cfg["paths"]["pvf10_grouped"]
        derived = configured in ("data/processed/pvf10_grouped", ".smoke/data/pvf10_grouped") and os.getenv("SOLARVISION_SMOKE_DATA") != "provided"
        return dvc_lock_fingerprint("prepare_pvf10_grouped") if derived else tree_fingerprint(ROOT / configured)
    smoke = ROOT / ".smoke" / "data" / model
    provided = os.getenv("SOLARVISION_SMOKE_DATA") == "provided" and smoke.is_dir()
    return tree_fingerprint(smoke) if provided else dvc_lock_fingerprint("clean_yolo")


def idempotency_key(model, profile, fingerprint, hyper):
    return hashlib.sha256(json.dumps([model, profile, fingerprint, hyper], sort_keys=True, default=str).encode()).hexdigest()


# ------------------------------------------------------------------------------------------------ gates
def last_fingerprint(model, profile, scope="real"):
    with closing(connect()) as conn:
        row = conn.execute("select fingerprint from data_state where scope=? and model=? and profile=?", (scope, model, profile)).fetchone()
    return row["fingerprint"] if row else None


def remember_fingerprint(model, profile, fingerprint, scope="real"):
    with closing(connect()) as conn:
        conn.execute("insert into data_state(scope, model, profile, fingerprint, updated_at) values(?,?,?,?,?) on conflict(scope, model, profile) "
                     "do update set fingerprint=excluded.fingerprint, updated_at=excluded.updated_at", (scope, model, profile, fingerprint, time.time()))


def check_gates(event, fingerprint, idem_key, policy, override_cooldown=False, now=None):
    """Decide whether a training may start: {proceed: bool, outcome, detail}. Evaluated in a fixed order."""
    now = now or time.time()
    trigger, model, profile = event["trigger"], event["model"], event["profile"]
    payload = event.get("payload") or {}
    scope = event.get("scope", "real")
    if trigger in ("new_data", "schedule"):
        if fingerprint is None:
            return {"proceed": False, "outcome": "data_unavailable", "detail": "no data fingerprint: data missing or not versioned"}
        if fingerprint == last_fingerprint(model, profile, scope):
            return {"proceed": False, "outcome": "no_new_data", "detail": "data version unchanged since the last started training"}
    if trigger == "drift_signal" and not event.get("synthetic"):
        # Drift is unsupervised evidence: it never starts a supervised training without validated, labelled, NEW data.
        if not payload.get("confirmed"):
            return {"proceed": False, "outcome": "drift_not_confirmed", "detail": "drift is not confirmed over the required number of windows"}
        wanted = int((policy.get("drift_signal") or {}).get("min_labeled_samples", 50))
        if int(payload.get("labeled_samples", 0)) < wanted:
            return {"proceed": False, "outcome": "drift_without_labels",
                    "detail": f"{int(payload.get('labeled_samples', 0))} labelled samples available, {wanted} required: drift alone never triggers a supervised training"}
        if fingerprint is None:
            return {"proceed": False, "outcome": "data_unavailable", "detail": "no data fingerprint for the labelled data"}
        if fingerprint == last_fingerprint(model, profile, scope):
            return {"proceed": False, "outcome": "no_new_data", "detail": "the labelled data version was already used by the last training"}
    if trigger == "performance_degradation":
        drop = float(payload.get("baseline", 0)) - float(payload.get("value", 0))
        if drop < float(policy["performance_degradation"]["min_drop"]):
            return {"proceed": False, "outcome": "no_degradation", "detail": f"drop {drop:.4f} below {policy['performance_degradation']['min_drop']}"}
    with closing(connect()) as conn:
        same = conn.execute("select status, run_id from trainings where idem_key=?", (idem_key,)).fetchone()
        if same and same["status"] in ("running", "completed"):
            return {"proceed": False, "outcome": "identical_training" if same["status"] == "completed" else "already_running",
                    "detail": f"training {same['run_id']} with the same model/data/hyper-parameters is {same['status']}"}
        last = conn.execute("select started_at, run_id from trainings where model=? and profile=? and scope=? order by started_at desc limit 1", (model, profile, scope)).fetchone()
    cooldown = float(policy["cooldown_hours"]) * 3600
    if last and not override_cooldown and now - last["started_at"] < cooldown:
        return {"proceed": False, "outcome": "cooldown", "detail": f"last training {last['run_id']} started {(now - last['started_at']) / 3600:.2f} h ago (< {policy['cooldown_hours']} h)"}
    return {"proceed": True, "outcome": None, "detail": "gates passed"}


def begin_training(idem_key, model, profile, run_id, event_id, fingerprint, scope="real"):
    """Atomically claim the idempotency key. False when an identical training is running/completed."""
    with closing(connect()) as conn:
        try:
            conn.execute("insert into trainings(idem_key, model, profile, run_id, event_id, fingerprint, started_at, finished_at, status, scope) values(?,?,?,?,?,?,?,?,?,?)",
                         (idem_key, model, profile, run_id, event_id, fingerprint, time.time(), None, "running", scope))
            return True
        except sqlite3.IntegrityError:
            row = conn.execute("select status from trainings where idem_key=?", (idem_key,)).fetchone()
            if row["status"] == "failed":  # a failed attempt may be retried (cooldown permitting)
                conn.execute("update trainings set run_id=?, event_id=?, started_at=?, finished_at=null, status='running' where idem_key=?",
                             (run_id, event_id, time.time(), idem_key))
                return True
            return False


def finish_training(idem_key, status):
    with closing(connect()) as conn:
        conn.execute("update trainings set status=?, finished_at=? where idem_key=?", (status, time.time(), idem_key))


def summary(limit=10, scope=None):
    """Recent triggers for the MLOps Center (empty lists when the ledger does not exist yet). ``scope`` filters 'real'/'test';
    ``counts`` always reports both so the UI can show that test evidence exists without mixing it with real events."""
    if not (state_dir() / "ct" / "ct.sqlite3").is_file():
        return {"available": False, "events": [], "duplicates": 0, "counts": {"real": 0, "test": 0}}
    where, args = ("where scope=?", [scope]) if scope else ("", [])
    with closing(connect()) as conn:
        events = [dict(r) for r in conn.execute(
            "select event_id, received_at, trigger, model, profile, source, synthetic, reason, status, outcome, detail, run_id, finished_at, scope "
            f"from events {where} order by received_at desc limit ?", (*args, limit))]
        duplicates = conn.execute("select count(*) from event_log where status='duplicate_delivery'").fetchone()[0]
        counts = {r["scope"]: r["n"] for r in conn.execute("select scope, count(*) n from events group by scope")}
    return {"available": True, "events": events, "duplicates": duplicates, "counts": {"real": counts.get("real", 0), "test": counts.get("test", 0)}}


def reclassify(event_ids, scope, reason):
    """Audited, non-destructive relabelling of events (and their trainings / data state) as 'real' or 'test'."""
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {SCOPES}")
    changed = []
    with closing(connect()) as conn:
        for event_id in event_ids:
            row = conn.execute("select scope, model, profile, idem_key from events where event_id=?", (event_id,)).fetchone()
            if row is None or row["scope"] == scope:
                continue
            conn.execute("update events set scope=? where event_id=?", (scope, event_id))
            conn.execute("update trainings set scope=? where event_id=?", (scope, event_id))
            _log(conn, event_id, "reclassified", f"scope {row['scope']} -> {scope}: {reason}")
            changed.append(event_id)
    return changed


def move_data_state(model, profile, to_scope, from_scope="real"):
    """Re-scope the remembered data version (used when it was written by test events, so real new data is not hidden)."""
    with closing(connect()) as conn:
        row = conn.execute("select 1 from data_state where scope=? and model=? and profile=?", (from_scope, model, profile)).fetchone()
        if row is None:
            return False
        conn.execute("insert or replace into data_state(scope, model, profile, fingerprint, updated_at) "
                     "select ?, model, profile, fingerprint, updated_at from data_state where scope=? and model=? and profile=?", (to_scope, from_scope, model, profile))
        conn.execute("delete from data_state where scope=? and model=? and profile=?", (from_scope, model, profile))
        return True


# ------------------------------------------------------------------------------------ serving verification
def find_sample_image(root):
    for item in sorted(Path(root).rglob("*")) if Path(root).is_dir() else []:
        if item.suffix.lower() in IMAGE_SUFFIXES and item.is_file():
            return item
    return None


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


ENDPOINTS = {"classifier": ("/predict/classify", {"thermal_confirmed": "true"}), "panel": ("/predict/panels", {}), "defect": ("/predict/defects", {})}


def probe_api(registry_uri, served_key, image, expect_version=None, expect_md5=None, timeout=300):
    """Start a REAL FastAPI in registry mode on a free port, check what it serves and run one real inference.
    Never raises for a bad model: returns {ok, checks, error}. History is written to a throw-away SQLite file."""
    import httpx

    port, workdir = _free_port(), Path(tempfile.mkdtemp(prefix="sv-probe-"))
    env = {**os.environ, "SOLARVISION_MODEL_SOURCE": "registry", "SOLARVISION_MLFLOW_URI": registry_uri,
           "SOLARVISION_HISTORY_DB": str(workdir / "history.sqlite3"), "SOLARVISION_ENVIRONMENT": "ct-probe",
           "PYTHONPATH": str(ROOT), "YOLO_CONFIG_DIR": str(workdir / "ultralytics")}
    log = open(workdir / "api.log", "w")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "src.api.main:app", "--host", "127.0.0.1", "--port", str(port)],
                            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    base, checks, error = f"http://127.0.0.1:{port}", {}, None
    try:
        deadline = time.time() + timeout
        ready = False
        while time.time() < deadline and proc.poll() is None:
            try:
                if httpx.get(f"{base}/ready", timeout=3).status_code == 200:
                    ready = True
                    break
            except httpx.HTTPError:
                pass
            time.sleep(2)
        checks["ready"] = ready
        if not ready:
            log.flush()
            raise RuntimeError("API not ready (models refused or failed to load): " + (workdir / "api.log").read_text(errors="replace")[-600:])
        served = httpx.get(f"{base}/version", timeout=10).json()
        info = served["models"].get(served_key, {})
        checks["served"] = {"version": info.get("version"), "md5": info.get("md5")}
        if expect_version is not None and str(info.get("version")) != str(expect_version):
            raise RuntimeError(f"API serves {served_key} version {info.get('version')}, expected {expect_version}")
        if expect_md5 and info.get("md5") != expect_md5:
            raise RuntimeError(f"API serves {served_key} md5 {info.get('md5')}, expected {expect_md5}")
        path, data = ENDPOINTS[served_key]
        with open(image, "rb") as handle:
            response = httpx.post(base + path, files={"file": (Path(image).name, handle, "image/png" if Path(image).suffix == ".png" else "application/octet-stream")}, data=data, timeout=120)
        checks["inference_status"] = response.status_code
        if response.status_code != 200:
            raise RuntimeError(f"real inference failed: HTTP {response.status_code} {response.text[:200]}")
        checks["inference_keys"] = sorted(response.json())[:6]
    except Exception as exc:  # noqa: BLE001
        error = str(exc)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
    return {"ok": error is None, "checks": checks, "error": error, "port": port}
