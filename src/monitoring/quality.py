"""Supervised model quality from REAL ground truth only.

Without labels the quality is "unavailable": the mean confidence of predictions is never an accuracy. Classification:
accuracy, macro precision/recall/F1. Detection: mAP50 and mAP50:95 with the same 101-point interpolation as Ultralytics.
"""

import json

import numpy as np


def classification_metrics(y_true, y_pred):
    labels = sorted(set(y_true) | set(y_pred))
    precisions, recalls, f1s, per_class = [], [], [], {}
    for label in labels:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == label and p == label)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != label and p == label)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == label and p != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        precisions.append(precision), recalls.append(recall), f1s.append(f1)
        per_class[label] = {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4), "support": sum(1 for t in y_true if t == label)}
    return {"n": len(y_true), "accuracy": round(sum(t == p for t, p in zip(y_true, y_pred)) / len(y_true), 4),
            "macro_precision": round(float(np.mean(precisions)), 4), "macro_recall": round(float(np.mean(recalls)), 4),
            "macro_f1": round(float(np.mean(f1s)), 4), "per_class": per_class}


def iou(a, b):
    ix1, iy1, ix2, iy2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def compute_ap(recall, precision):
    """101-point interpolated AP (identical to ultralytics.utils.metrics.compute_ap)."""
    mrec, mpre = np.concatenate(([0.0], recall, [1.0])), np.concatenate(([1.0], precision, [0.0]))
    mpre = np.flip(np.maximum.accumulate(np.flip(mpre)))
    x = np.linspace(0, 1, 101)
    return float(np.trapezoid(np.interp(x, mrec, mpre), x))


def average_precision(images, class_id, threshold):
    """AP of one class at one IoU threshold. ``images``: list of (gt_boxes [{class_id,bbox_xyxy}], predicted [{class_id,confidence,bbox_xyxy}])."""
    ground = {i: [g["bbox_xyxy"] for g in gts if g["class_id"] == class_id] for i, (gts, _) in enumerate(images)}
    total = sum(len(v) for v in ground.values())
    if total == 0:
        return None
    predictions = sorted(((p["confidence"], i, p["bbox_xyxy"]) for i, (_, preds) in enumerate(images) for p in preds if p["class_id"] == class_id), reverse=True)
    used = {i: [False] * len(v) for i, v in ground.items()}
    tp = []
    for _, image, box in predictions:
        best, best_iou = -1, threshold
        for index, truth in enumerate(ground[image]):
            overlap = iou(box, truth)
            if not used[image][index] and overlap >= best_iou:
                best, best_iou = index, overlap
        if best >= 0:
            used[image][best] = True
        tp.append(1.0 if best >= 0 else 0.0)
    if not tp:
        return 0.0
    tp = np.cumsum(tp)
    fp = np.arange(1, len(tp) + 1) - tp
    return compute_ap(tp / total, tp / np.maximum(tp + fp, 1e-16))


def detection_metrics(images):
    classes = sorted({g["class_id"] for gts, _ in images for g in gts})
    if not classes:
        return None
    thresholds = np.linspace(0.5, 0.95, 10)
    table = np.array([[average_precision(images, c, t) for t in thresholds] for c in classes], dtype=float)
    return {"n": len(images), "map50": round(float(table[:, 0].mean()), 4), "map50_95": round(float(table.mean()), 4), "classes": classes}


def evaluate_model(model, rows, cfg, baseline=None):
    """Quality of ``model`` ('classify'|'panels'|'defects' rows with ground truth). Always returns an explicit state."""
    labelled = [r for r in rows if r.get("ground_truth")]
    minimum = cfg["quality"]["min_labeled"]
    if not labelled:
        return {"state": "unavailable_no_ground_truth", "n_labeled": 0, "min_labeled": minimum, "metrics": None, "baseline": baseline}
    if len(labelled) < minimum:
        return {"state": "insufficient_labels", "n_labeled": len(labelled), "min_labeled": minimum, "metrics": None, "baseline": baseline}
    if model == "classify":
        truth = [json.loads(r["ground_truth"]).get("label") for r in labelled]
        pairs = [(t, r["predicted_class"]) for t, r in zip(truth, labelled) if t is not None and r["predicted_class"] is not None]
        metrics = classification_metrics([a for a, _ in pairs], [b for _, b in pairs]) if pairs else None
        key = "macro_f1"
    else:
        images = [(json.loads(r["ground_truth"]).get("boxes", []), json.loads(r["detections"] or "[]")) for r in labelled]
        metrics = detection_metrics(images)
        key = "map50"
    if metrics is None:
        return {"state": "unavailable_no_ground_truth", "n_labeled": len(labelled), "min_labeled": minimum, "metrics": None, "baseline": baseline}
    state = "measured"
    if baseline and baseline.get("metric") == key and baseline["value"] - metrics[key] >= cfg["quality"]["degradation_drop"]:
        state = "degraded"
    return {"state": state, "n_labeled": len(labelled), "min_labeled": minimum, "metrics": metrics, "baseline": baseline, "headline": key}
