"""Data drift and prediction drift for image models (numpy only, no Evidently).

Why not Evidently: it pulls pandas/scikit-learn/plotly and tight numpy pins into an environment whose FastAPI/Prefect/
SQLAlchemy/PyTorch pins are already validated, and its tabular presets do not fit raw images anyway. The monitored
signal here is a small, privacy-preserving descriptor vector per image (see ``features``), compared against a versioned
reference of the *same domain* with three complementary statistics:

* PSI (population stability index, quantile bins fixed by the reference): magnitude of the shift; < 0.1 stable,
  0.1-0.25 moderate, > 0.25 major (industry convention). Robust to sample size, insensitive to ordering.
* two-sample Kolmogorov-Smirnov (statistic + asymptotic p-value): significance of a shift of a continuous variable.
  With large samples KS flags negligible shifts, so a feature drifts only if PSI >= threshold AND p < alpha AND D >= min.
* Jensen-Shannon divergence (base 2, bounded 0..1): distance between categorical distributions (predicted classes)
  and between aggregated intensity histograms; symmetric and defined when a class is absent from one side.

Data drift = shift of the INPUTS. Prediction drift = shift of the model OUTPUTS (classes, confidences, box counts).
Neither proves concept drift (a change of the input->label relation), which needs ground truth: see ``quality``.
"""

import hashlib
import json
import math
import time

import numpy as np

from src.monitoring import config, features, store

EPS = 1e-4
SAMPLE_CAP = 1000
STATES = ("insufficient_data", "no_drift", "drift_suspected", "drift_confirmed", "reference_missing")


# ------------------------------------------------------------------------------------------------------ statistics
def bin_edges(values, bins=10):
    """Interior bin edges from the reference quantiles; a (near) constant reference gets a narrow band so shifts stay detectable."""
    values = np.asarray(values, dtype=float)
    edges = np.unique(np.quantile(values, np.linspace(0, 1, bins + 1)[1:-1]))
    if len(edges) >= 2:
        return edges.tolist()
    centre = float(np.median(values))
    tolerance = max(1e-6, abs(centre) * 1e-3)
    return [centre - tolerance, centre + tolerance]


def proportions(values, edges):
    counts = np.bincount(np.digitize(np.asarray(values, dtype=float), edges), minlength=len(edges) + 1).astype(float)
    return (counts / max(counts.sum(), 1)).tolist()


def psi(reference_props, current_props):
    r = np.clip(np.asarray(reference_props, dtype=float), EPS, None)
    c = np.clip(np.asarray(current_props, dtype=float), EPS, None)
    return float(np.sum((c - r) * np.log(c / r)))


def ks_sf(x):
    if x < 0.2:
        return 1.0
    return float(min(1.0, max(0.0, 2 * sum((-1) ** (j - 1) * math.exp(-2 * j * j * x * x) for j in range(1, 101)))))


def ks_two_sample(a, b):
    """(D, asymptotic two-sided p-value) of the two-sample KS test; pure numpy (matches scipy.stats.ks_2samp asymptotic mode)."""
    a, b = np.sort(np.asarray(a, dtype=float)), np.sort(np.asarray(b, dtype=float))
    both = np.concatenate([a, b])
    d = float(np.max(np.abs(np.searchsorted(a, both, side="right") / len(a) - np.searchsorted(b, both, side="right") / len(b))))
    en = math.sqrt(len(a) * len(b) / (len(a) + len(b)))
    return d, ks_sf((en + 0.12 + 0.11 / en) * d)


def js_divergence(p, q):
    p, q = np.asarray(p, dtype=float), np.asarray(q, dtype=float)
    p, q = p / max(p.sum(), EPS), q / max(q.sum(), EPS)
    m = (p + q) / 2

    def kl(x, y):
        mask = x > 0
        return float(np.sum(x[mask] * np.log2(x[mask] / y[mask])))

    return max(0.0, min(1.0, (kl(p, m) + kl(q, m)) / 2))


def chi2_sf(x, dof):
    """Upper tail of the chi-square distribution (regularised incomplete gamma, series / continued fraction); no scipy needed."""
    if x <= 0 or dof <= 0:
        return 1.0
    a, z = dof / 2.0, x / 2.0
    if z < a + 1:  # lower series
        term = total = 1.0 / a
        for n in range(1, 500):
            term *= z / (a + n)
            total += term
            if abs(term) < abs(total) * 1e-12:
                break
        return float(max(0.0, min(1.0, 1 - total * math.exp(-z + a * math.log(z) - math.lgamma(a)))))
    tiny, b = 1e-300, z + 1 - a  # Lentz continued fraction for the upper tail
    c, d = 1 / tiny, 1 / b
    h = d
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-12:
            break
    return float(max(0.0, min(1.0, math.exp(-z + a * math.log(z) - math.lgamma(a)) * h)))


def categorical_test(reference, observed):
    """(JS divergence, chi-square p-value) of observed labels against reference proportions. The p-value tells whether a JS value
    could be sampling noise: with few samples over 10 classes JS is noisy, so a class shift needs BOTH a large JS and a small p."""
    labels = sorted(set(reference) | set(observed))
    n = len(observed)
    counts = [sum(1 for o in observed if o == label) for label in labels]
    expected = [max(reference.get(label, 0.0), 1e-3) * n for label in labels]
    statistic = sum((c - e) ** 2 / e for c, e in zip(counts, expected))
    return categorical_js(reference, observed), chi2_sf(statistic, max(len(labels) - 1, 1))


def categorical_js(reference, observed):
    """JS divergence between {label: proportion} (reference) and a list of observed labels (union of categories)."""
    labels = sorted(set(reference) | set(observed))
    total = max(len(observed), 1)
    return js_divergence([reference.get(label, 0.0) for label in labels], [sum(1 for o in observed if o == label) / total for label in labels])


# ---------------------------------------------------------------------------------------------------- references
def _entry(values):
    values = np.asarray(values, dtype=float)
    edges = bin_edges(values)
    sample = values if len(values) <= SAMPLE_CAP else np.random.default_rng(0).choice(values, SAMPLE_CAP, replace=False)
    return {"n": int(len(values)), "mean": round(float(values.mean()), 5), "std": round(float(values.std()), 5), "edges": edges,
            "props": proportions(values, edges), "values": [round(float(v), 4) for v in np.sort(sample)]}


def prediction_view(rows, task):
    """Outputs used for prediction drift: top-1 class + confidence (classification) or per-detection confidence + boxes per image."""
    if task == "classify":
        return {"classes": [r["predicted_class"] for r in rows if r["predicted_class"] is not None],
                "confidence": [float(r["confidence"]) for r in rows if r["confidence"] is not None]}
    boxes, confidence = [], []
    for r in rows:
        found = json.loads(r["detections"]) if r.get("detections") else []
        boxes.append(len(found))
        confidence += [d["confidence"] for d in found]
    return {"n_detections": boxes, "confidence": confidence}


def build_reference(domain, feature_rows, prediction_rows=None, source=None, quality_baseline=None):
    """Reference document from ``feature_rows`` (dicts from ``features.describe``) and optional model outputs on the same images."""
    if len(feature_rows) < 30:
        raise ValueError("a reference needs at least 30 images")
    body = {"schema": 1, "domain": domain, "n_images": len(feature_rows), "source": source or {},
            "features": {name: _entry([row[name] for row in feature_rows]) for name in features.FEATURES},
            "intensity_hist": np.mean([row["hist"] for row in feature_rows], axis=0).round(5).tolist(), "prediction": None,
            "quality_baseline": quality_baseline}
    if prediction_rows:
        view = prediction_view(prediction_rows, domain)
        prediction = {"n": len(prediction_rows)}
        if "classes" in view:
            labels = sorted(set(view["classes"]))
            prediction["classes"] = {label: round(view["classes"].count(label) / len(view["classes"]), 5) for label in labels}
        if view.get("n_detections") is not None:
            prediction["n_detections"] = _entry(view["n_detections"])
        if view["confidence"]:
            prediction["confidence"] = _entry(view["confidence"])
        body["prediction"] = prediction
    version = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]
    return {**body, "version": version, "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}


def save_reference(reference, directory=None):
    folder = (directory or config.references_dir()) / reference["domain"]
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"reference-{reference['version']}.json"
    target.write_text(json.dumps(reference, indent=1), encoding="utf-8")
    (folder / "CURRENT").write_text(reference["version"], encoding="utf-8")
    return target


def load_reference(domain, directory=None, version=None):
    folder = (directory or config.references_dir()) / domain
    try:
        version = version or (folder / "CURRENT").read_text(encoding="utf-8").strip()
        return json.loads((folder / f"reference-{version}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# -------------------------------------------------------------------------------------------------- evaluation
def compare_numeric(entry, values, thresholds):
    d, p = ks_two_sample(entry["values"], values)
    score = psi(entry["props"], proportions(values, entry["edges"]))
    drifted = score >= thresholds["psi"] and p < thresholds["ks_pvalue"] and d >= thresholds["ks_stat_min"]
    return {"psi": round(score, 4), "ks_stat": round(d, 4), "ks_p": round(p, 6), "drifted": bool(drifted)}


def evaluate_data(reference, rows, cfg):
    """Window-level data drift of ``rows`` (prediction rows holding image descriptors) against ``reference``."""
    thresholds, minimum = cfg["thresholds"], cfg["evaluation"]["min_samples"]
    described = [json.loads(r["features"]) for r in rows if r.get("features")]
    if len(described) < minimum:
        return {"state": "insufficient_data", "n": len(described), "min_samples": minimum}
    result = {name: compare_numeric(reference["features"][name], [d[name] for d in described], thresholds) for name in features.FEATURES}
    js = js_divergence(reference["intensity_hist"], np.mean([d["hist"] for d in described], axis=0))
    result["intensity_hist"] = {"js": round(js, 4), "drifted": js >= thresholds["js_divergence"]}
    drifted = sorted(name for name, value in result.items() if value["drifted"])
    share = len(drifted) / len(result)
    return {"state": "drift" if share >= thresholds["feature_share"] else "no_drift", "n": len(described), "drifted_share": round(share, 4),
            "drifted_features": drifted, "features": result}


def evaluate_prediction(reference, rows, task, cfg):
    """Window-level prediction drift: the model OUTPUTS changed (not proof of concept drift)."""
    thresholds, minimum = cfg["thresholds"], cfg["evaluation"]["min_samples"]
    ref = reference.get("prediction")
    if not ref:
        return {"state": "reference_missing", "n": len(rows), "detail": "the reference holds no model outputs; rebuild it with --with-predictions"}
    if len(rows) < minimum:
        return {"state": "insufficient_data", "n": len(rows), "min_samples": minimum}
    view, outputs = prediction_view(rows, task), {}
    if "classes" in ref:
        score, p_value = categorical_test(ref["classes"], view["classes"])
        outputs["predicted_class"] = {"js": round(score, 4), "chi2_p": round(p_value, 6), "drifted": bool(score >= thresholds["js_divergence"] and p_value < thresholds["ks_pvalue"])}
    if "n_detections" in ref and view.get("n_detections"):
        outputs["n_detections"] = compare_numeric(ref["n_detections"], view["n_detections"], thresholds)
    if "confidence" in ref and len(view["confidence"]) >= 10:
        outputs["confidence"] = compare_numeric(ref["confidence"], view["confidence"], thresholds)
    if not outputs:
        return {"state": "insufficient_data", "n": len(rows), "min_samples": minimum, "detail": "no comparable output"}
    drifted = sorted(name for name, value in outputs.items() if value["drifted"])
    share = len(drifted) / len(outputs)
    return {"state": "drift" if share >= thresholds["output_share"] else "no_drift", "n": len(rows), "drifted_share": round(share, 4),
            "drifted_features": drifted, "features": outputs}


# ---------------------------------------------------------------------------- windows, persistence, confirmation
def _last_window(conn, domain, kind, origin):
    return conn.execute("select * from drift_windows where domain=? and kind=? and origin=? order by id desc limit 1", (domain, kind, origin)).fetchone()


def run_once(domain, cfg, directory=None, db_path=None, origin="production", now=None):
    """Close at most one window per kind when enough NEW predictions exist, persist it, and return the current state.

    A window closes when ``window_size`` new predictions are pending, or when at least ``min_samples`` are pending and the
    oldest is ``window_minutes`` old. Windows never overlap, so persistence across windows is evidence from distinct data."""
    from contextlib import closing

    now = now or time.time()
    reference = load_reference(domain, directory)
    evaluation = cfg["evaluation"]
    out = {}
    if reference is None:
        return {kind: {"state": "reference_missing", "pending": 0, "consecutive": 0, "reference_version": None} for kind in ("data", "prediction")}
    for kind in ("data", "prediction"):
        with closing(store.connect(db_path)) as conn:
            last = _last_window(conn, domain, kind, origin)
        after = last["last_prediction_id"] if last else 0
        rows = [r for r in store.rows_after(domain, after, origin=origin, path=db_path) if now - r["ts"] <= evaluation["max_age_hours"] * 3600]
        close = len(rows) >= evaluation["window_size"] or (len(rows) >= evaluation["min_samples"] and now - rows[0]["ts"] >= evaluation["window_minutes"] * 60)
        if close:
            batch = rows[: evaluation["window_size"]]
            result = evaluate_data(reference, batch, cfg) if kind == "data" else evaluate_prediction(reference, batch, domain, cfg)
            if result["state"] in ("drift", "no_drift"):
                with closing(store.connect(db_path)) as conn, conn:
                    conn.execute("insert into drift_windows(domain, kind, evaluated_at, first_prediction_id, last_prediction_id, n, state, drifted_share, reference_version, details, origin) "
                                 "values(?,?,?,?,?,?,?,?,?,?,?)", (domain, kind, now, batch[0]["id"], batch[-1]["id"], result["n"], result["state"],
                                                                  result.get("drifted_share"), reference["version"], json.dumps(result), origin))
                rows = rows[len(batch):]
        out[kind] = status(domain, kind, cfg, db_path, origin, pending=len(rows), reference_version=reference["version"])
    return out


def status(domain, kind, cfg, db_path=None, origin="production", pending=0, reference_version=None):
    """Current state of one (domain, kind): insufficient_data | no_drift | drift_suspected | drift_confirmed."""
    from contextlib import closing

    confirm = cfg["evaluation"]["confirm_windows"]
    with closing(store.connect(db_path)) as conn:
        recent = conn.execute("select * from drift_windows where domain=? and kind=? and origin=? order by id desc limit ?", (domain, kind, origin, max(confirm, 5))).fetchall()
    consecutive = 0
    for window in recent:
        if window["state"] != "drift":
            break
        consecutive += 1
    last = recent[0] if recent else None
    if last is None:
        state = "insufficient_data"
    elif consecutive >= confirm:
        state = "drift_confirmed"
    elif consecutive >= 1:
        state = "drift_suspected"
    else:
        state = "no_drift"
    details = json.loads(last["details"]) if last else None
    return {"state": state, "pending": pending, "consecutive": consecutive, "required_windows": confirm, "windows_evaluated": len(recent),
            "reference_version": reference_version or (last["reference_version"] if last else None),
            "last_window": None if last is None else {"id": last["id"], "n": last["n"], "state": last["state"], "evaluated_at": last["evaluated_at"],
                                                    "first_prediction_id": last["first_prediction_id"], "last_prediction_id": last["last_prediction_id"],
                                                    "drifted_share": last["drifted_share"], "drifted_features": (details or {}).get("drifted_features", [])},
            "origin": origin}
