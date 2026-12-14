"""Bridge from CONFIRMED monitoring drift to the Continuous Training control plane (phase 8 mechanism, unchanged).

drift confirmed over N disjoint windows -> count REAL labelled samples -> deterministic event id (same drift window =
same event, so a redelivery never trains twice) -> CT event with payload.source = 'monitoring'. The CT gates then decide:
confirmed drift, enough validated labels, a NEW labelled data version, cooldown, identical training, and approval for
profile=full. Unsupervised drift alone never starts a supervised training; a candidate is never promoted by this module.
"""

from contextlib import closing

from src.monitoring import config, drift, store
from src.orchestration import ct

KINDS = ("data", "prediction")


def labelled_count(domain, db_path=None, origin="production"):
    with closing(store.connect(db_path)) as conn:
        return conn.execute("select count(*) from predictions where task=? and origin=? and status='ok' and ground_truth is not null", (domain, origin)).fetchone()[0]


def assess(domain, cfg, db_path=None, origin="production", ct_policy=None):
    """Decide whether a CT drift event must be emitted. Pure read: nothing is written."""
    states = {kind: drift.status(domain, kind, cfg, db_path, origin) for kind in KINDS}
    confirmed = [kind for kind, value in states.items() if value["state"] == "drift_confirmed"]
    summary = {kind: {"state": value["state"], "consecutive": value["consecutive"], "required": value["required_windows"]} for kind, value in states.items()}
    if not confirmed:
        return {"emit": False, "reason": "no confirmed drift", "states": summary}
    windows = {kind: states[kind]["last_window"]["id"] for kind in confirmed}
    # Window ids restart at 1 when a monitoring database is recreated: the close time keeps two different histories from sharing an event id.
    closed_at = {kind: round(states[kind]["last_window"]["evaluated_at"], 3) for kind in confirmed}
    model = config.MODEL_OF[domain]
    labelled = labelled_count(domain, db_path, origin)
    wanted = int(((ct_policy or ct.load_policy()).get("drift_signal") or {}).get("min_labeled_samples", 50))
    payload = {"source": "monitoring", "confirmed": True, "domain": domain, "kinds": confirmed, "windows": windows,
               "reference_version": states[confirmed[0]]["reference_version"], "labeled_samples": labelled, "origin": origin,
               "drifted_features": sorted({f for kind in confirmed for f in states[kind]["last_window"]["drifted_features"]})}
    return {"emit": True, "model": model, "event_id": ct.derive_event_id("drift_signal", model, "full", None, {"domain": domain, "windows": windows, "closed_at": closed_at, "origin": origin, "labels_ready": labelled >= wanted}),
            "reason": f"{'+'.join(confirmed)} drift confirmed over {states[confirmed[0]]['required_windows']} windows (reference {payload['reference_version']})",
            "payload": payload, "states": summary}
