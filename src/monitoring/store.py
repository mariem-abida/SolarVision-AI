"""Persistent prediction log for ML monitoring (SQLite, separate from the inspection history).

One row per prediction request: model identity, task, image *descriptors* (no pixels, no file name), outcome, timing and,
when it really exists, the ground truth. ``inspection_id`` is unique so a prediction is never stored twice.
Retention is enforced by ``prune`` (age and row cap). Monitoring failures must never break an inference.
"""

import json
import sqlite3
import time
import uuid
from contextlib import closing

from src.monitoring import config

SCHEMA = """
create table if not exists predictions(
  id integer primary key autoincrement, ts real not null, inspection_id text unique, task text not null,
  model_id text, model_name text, model_version text, model_md5 text, origin text not null default 'production',
  status text not null, error_type text, features text, predicted_class text, confidence real,
  n_detections integer, detections text, inference_ms real, request_ms real, ground_truth text, ground_truth_ts real);
create index if not exists predictions_task_id on predictions(task, id);
create index if not exists predictions_ts on predictions(ts);
create table if not exists drift_windows(
  id integer primary key autoincrement, domain text not null, kind text not null, evaluated_at real not null,
  first_prediction_id integer, last_prediction_id integer, n integer, state text not null, drifted_share real,
  reference_version text, details text, origin text not null default 'production');
create index if not exists drift_windows_key on drift_windows(domain, kind, id);
create table if not exists quality_snapshots(
  id integer primary key autoincrement, model text not null, evaluated_at real not null, n_labeled integer,
  state text not null, metrics text, baseline text, origin text not null default 'production');
"""


def connect(path=None):
    path = path or config.database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("pragma journal_mode=wal")
    conn.executescript(SCHEMA)
    return conn


def record(task, status, *, model_id=None, model_name=None, model_version=None, model_md5=None, origin="production", features=None,
           predicted_class=None, confidence=None, detections=None, inference_ms=None, request_ms=None, error_type=None,
           inspection_id=None, ts=None, path=None):
    """Insert one prediction; returns False when ``inspection_id`` was already stored."""
    boxes = None
    if detections is not None:
        boxes = json.dumps([{"class_id": d["class_id"], "confidence": round(float(d["confidence"]), 5),
                             "bbox_xyxy": [round(float(c), 1) for c in d["bbox_xyxy"]]} for d in detections])
    with closing(connect(path)) as conn, conn:
        cursor = conn.execute(
            "insert or ignore into predictions(ts, inspection_id, task, model_id, model_name, model_version, model_md5, origin, status, error_type, "
            "features, predicted_class, confidence, n_detections, detections, inference_ms, request_ms) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ts or time.time(), inspection_id or f"{status}-{uuid.uuid4().hex}", task, model_id, model_name, model_version, model_md5, origin, status,
             error_type, json.dumps(features) if features else None, predicted_class, confidence,
             None if detections is None else len(detections), boxes, inference_ms, request_ms))
        return cursor.rowcount == 1


def rows_after(task, after_id=0, origin=None, status="ok", limit=100_000, path=None):
    where, args = ["task=?", "id>?"], [task, after_id]
    if status:
        where.append("status=?")
        args.append(status)
    if origin:
        where.append("origin=?")
        args.append(origin)
    with closing(connect(path)) as conn:
        found = conn.execute(f"select * from predictions where {' and '.join(where)} order by id limit ?", (*args, limit)).fetchall()
    return [dict(r) for r in found]


def attach_ground_truth(inspection_id, truth, path=None):
    """Attach a real label (classification: {'label': name}; detection: {'boxes': [{'class_id', 'bbox_xyxy'}]}). False if unknown id."""
    with closing(connect(path)) as conn, conn:
        return conn.execute("update predictions set ground_truth=?, ground_truth_ts=? where inspection_id=?",
                            (json.dumps(truth), time.time(), inspection_id)).rowcount == 1


def prune(retention_days, max_rows, path=None):
    """Retention policy: drop predictions older than ``retention_days`` and keep at most ``max_rows`` (newest). Labelled rows are kept
    until they are older than the retention period. Returns the number of deleted rows."""
    cutoff = time.time() - retention_days * 86400
    with closing(connect(path)) as conn, conn:
        removed = conn.execute("delete from predictions where ts < ?", (cutoff,)).rowcount
        excess = conn.execute("select count(*) from predictions").fetchone()[0] - max_rows
        if excess > 0:
            removed += conn.execute("delete from predictions where id in (select id from predictions where ground_truth is null order by id limit ?)", (excess,)).rowcount
        conn.execute("delete from drift_windows where evaluated_at < ?", (cutoff,))
        conn.execute("delete from quality_snapshots where evaluated_at < ?", (cutoff,))
    return removed


def counts(path=None):
    with closing(connect(path)) as conn:
        return {r["task"]: r["n"] for r in conn.execute("select task, count(*) n from predictions group by task")}
