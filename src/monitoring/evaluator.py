"""In-process periodic evaluator: closes drift windows, computes supervised quality, enforces retention, updates gauges."""

import json
import logging
import threading
import time
from contextlib import closing

from src.monitoring import config, drift, metrics, quality, runtime, store

logger = logging.getLogger(__name__)


def evaluate_quality(domain, cfg, db_path=None, origin="production"):
    reference = drift.load_reference(domain)
    baseline = (reference or {}).get("quality_baseline")
    with closing(store.connect(db_path)) as conn:
        rows = [dict(r) for r in conn.execute("select * from predictions where task=? and origin=? and status='ok' and ground_truth is not null order by id desc limit 5000", (domain, origin))]
    result = quality.evaluate_model(domain, rows, cfg, baseline)
    with closing(store.connect(db_path)) as conn, conn:
        conn.execute("insert into quality_snapshots(model, evaluated_at, n_labeled, state, metrics, baseline, origin) values(?,?,?,?,?,?,?)",
                     (domain, time.time(), result["n_labeled"], result["state"], json.dumps(result["metrics"]), json.dumps(baseline), origin))
    return result


def run_cycle(cfg=None, db_path=None, origin=None, publish=True):
    cfg, origin = cfg or config.load(), origin or runtime.origin()
    summary = {"drift": {}, "quality": {}}
    for domain in config.DOMAINS:
        states = drift.run_once(domain, cfg, db_path=db_path, origin=origin)
        summary["drift"][domain] = states
        result = evaluate_quality(domain, cfg, db_path, origin)
        summary["quality"][domain] = result
        if publish:
            for kind, state in states.items():
                metrics.publish_drift(domain, kind, state)
                last = state.get("last_window")
                if last:
                    with closing(store.connect(db_path)) as conn:
                        row = conn.execute("select details from drift_windows where id=?", (last["id"],)).fetchone()
                    metrics.publish_scores(domain, kind, json.loads(row["details"]) if row else None)
            metrics.publish_quality(config.MODEL_OF[domain], result)
    if publish:
        metrics.LAST_EVALUATION.set(time.time())
    return summary


class Evaluator:
    def __init__(self):
        self.stop = threading.Event()
        self.thread = None
        self.last_prune = 0.0

    def start(self):
        if not runtime.enabled() or self.thread:
            return
        self.thread = threading.Thread(target=self._loop, name="solarvision-monitoring", daemon=True)
        self.thread.start()

    def _loop(self):
        while not self.stop.is_set():
            cfg = config.load()
            try:
                run_cycle(cfg)
                if time.time() - self.last_prune > 3600:
                    store.prune(cfg["retention"]["days"], cfg["retention"]["max_rows"])
                    self.last_prune = time.time()
            except Exception:  # noqa: BLE001 - the loop must survive a bad cycle
                logger.exception("Monitoring evaluation failed")
            self.stop.wait(cfg["evaluation"]["interval_seconds"])

    def close(self):
        self.stop.set()
