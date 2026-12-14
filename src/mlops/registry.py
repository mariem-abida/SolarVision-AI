"""SolarVision MLflow Model Registry tooling (status / verify / sync-evidence / promote / rollback).

Everything is read from the real tracking store; nothing is invented. ``sync-evidence`` only copies
metrics that already exist in the repository's evaluation reports onto the registry runs.
Promotion uses registry *aliases* (MLflow 3 deprecates stages). Default alias: ``champion``.

  python -m src.mlops.registry --uri sqlite:///mlflow.db status
  python -m src.mlops.registry verify
  python -m src.mlops.registry sync-evidence
  python -m src.mlops.registry promote SolarVision-ResNet18-PVF10 1
  python -m src.mlops.registry rollback SolarVision-ResNet18-PVF10
  python -m src.mlops.registry resolve SolarVision-ResNet18-PVF10
  python -m src.mlops.registry trace            # model -> version -> run -> checkpoint md5 chain
  python -m src.mlops.registry serving-check    # does the API serve the champion checkpoints?
  python -m src.mlops.registry register-candidate <model> --run-id R --checkpoint P [--report J]
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_URI = "sqlite:///mlflow.db"
ALIAS = "champion"

# registered model -> (evaluation report, checkpoint, dvc source of the checkpoint)
MODELS = {
    "SolarVision-ResNet18-PVF10": (
        "reports/classification/resnet18/test_metrics.json",
        "models/classification/resnet18_best.pth",
    ),
    "SolarVision-ViT-Tiny-PVF10": (
        "reports/classification/vit_tiny/test_metrics.json",
        "models/classification/vit_tiny_best.pth",
    ),
    "SolarVision-YOLO11n-Panel-Detection": (
        "reports/detection/panel/test_metrics.json",
        "runs/detect/runs/solarvision/panel_detection_full/weights/best.pt",
    ),
    "SolarVision-YOLO11n-Defect-Detection": (
        "reports/detection/defect/test_metrics.json",
        "runs/solarvision/defect_detection_full-2/weights/best.pt",
    ),
}
# Gate used by promote: required key in the evaluation evidence (primary metric).
PRIMARY = {
    "SolarVision-ResNet18-PVF10": "test_macro_f1",
    "SolarVision-ViT-Tiny-PVF10": "test_macro_f1",
    "SolarVision-YOLO11n-Panel-Detection": "test_map50",
    "SolarVision-YOLO11n-Defect-Detection": "test_map50",
}


def client(uri):
    import mlflow  # lazy: constants/helpers above stay importable where MLflow is not installed (CI)
    from mlflow import MlflowClient

    mlflow.set_tracking_uri(uri)
    return MlflowClient(tracking_uri=uri, registry_uri=uri)


def checkpoint_md5(relative):
    """md5 recorded by DVC (dvc.lock stage out, else the sidecar .dvc file); None if unknown."""
    text = ""
    for candidate in (ROOT / "dvc.lock", ROOT / (relative + ".dvc")):
        if candidate.is_file():
            text = candidate.read_text(encoding="utf-8")
            if candidate.name == "dvc.lock":
                block = re.search(
                    r"-\s*path:\s*"
                    + re.escape(relative)
                    + r"\s*\n\s*hash:\s*md5\s*\n\s*md5:\s*([0-9a-f]{32})",
                    text,
                )
                if block:
                    return block.group(1)
            else:
                found = re.search(r"md5:\s*([0-9a-f]{32})", text)
                if found:
                    return found.group(1)
    return None


REPORT_KEYS = {
    "accuracy": "test_accuracy",
    "macro_precision": "test_macro_precision",
    "macro_recall": "test_macro_recall",
    "macro_f1": "test_macro_f1",
    "precision": "test_precision",
    "recall": "test_recall",
    "map50": "test_map50",
    "map50_95": "test_map50_95",
}


def metrics_from_report(report):
    """Evaluation-report keys -> registry metric names (only the known numeric ones)."""
    return {REPORT_KEYS[k]: float(v) for k, v in report.items() if k in REPORT_KEYS}


def report_metrics(name):
    path = ROOT / MODELS[name][0]
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    mapping = {
        "accuracy": "test_accuracy",
        "macro_precision": "test_macro_precision",
        "macro_recall": "test_macro_recall",
        "macro_f1": "test_macro_f1",
        "precision": "test_precision",
        "recall": "test_recall",
        "map50": "test_map50",
        "map50_95": "test_map50_95",
    }
    return {mapping[k]: float(v) for k, v in data.items() if k in mapping}


def versions(c, name):
    return sorted(
        c.search_model_versions(f"name='{name}'"), key=lambda v: int(v.version)
    )


def is_scientific_store(uri):
    """True when ``uri`` is the project's real tracking/registry store (./mlflow.db)."""
    if not uri.startswith("sqlite:///"):
        return False
    path = Path(uri[len("sqlite:///"):])
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve() == (ROOT / "mlflow.db").resolve()


def smoke_refusal(c, run_id):
    """Smoke runs may live in a smoke/temporary registry, never in the scientific one."""
    if c.get_run(run_id).data.tags.get("run_kind") == "smoke" and is_scientific_store(
        c.tracking_uri
    ):
        return "smoke runs can never be registered or promoted in the scientific registry"
    return None


def get_model(c, name):
    """Registered model or None when absent (sandbox stores may hold only a subset)."""
    try:
        return c.get_registered_model(name)
    except Exception:  # noqa: BLE001 - MlflowException RESOURCE_DOES_NOT_EXIST
        return None


def cmd_status(c, args):
    out = {"experiments": [], "models": []}
    for exp in c.search_experiments():
        runs = c.search_runs([exp.experiment_id])
        out["experiments"].append(
            {"id": exp.experiment_id, "name": exp.name, "runs": len(runs)}
        )
    for model in c.search_registered_models():
        entry = {"name": model.name, "aliases": dict(model.aliases), "versions": []}
        for v in versions(c, model.name):
            run = c.get_run(v.run_id)
            entry["versions"].append(
                {
                    "version": v.version,
                    "status": v.status,
                    "run_id": v.run_id,
                    "run_status": run.info.status,
                    "source": v.source,
                    "metrics": dict(run.data.metrics),
                    "tags": {k: t for k, t in v.tags.items()},
                }
            )
        out["models"].append(entry)
    print(json.dumps(out, indent=2, default=str))
    return 0


def verify_version(c, v):
    problems = []
    run = c.get_run(v.run_id)
    if v.status != "READY":
        problems.append(f"version status {v.status}")
    if run.info.status != "FINISHED":
        problems.append(f"run status {run.info.status}")
    if not run.data.metrics:
        problems.append("linked run has no metrics")
    try:
        logged = (
            c.get_logged_model(v.source.split("/")[-1])
            if v.source.startswith("models:/m-")
            else None
        )
        if logged is not None:
            location = logged.artifact_location
            if location.startswith("file:"):
                from urllib.parse import unquote, urlparse

                folder = Path(
                    unquote(
                        urlparse(location).path.lstrip("/")
                        if re.match(r"^/[A-Za-z]:", urlparse(location).path)
                        else urlparse(location).path
                    )
                )
                if not folder.exists():
                    problems.append(f"model artifacts missing: {folder}")
    except Exception as error:  # noqa: BLE001 - report any resolution failure as a problem
        problems.append(f"logged model not resolvable: {error}")
    return problems


def cmd_verify(c, args):
    failed = False
    for name in MODELS:
        vs = versions(c, name) if get_model(c, name) else []
        if not vs:
            print(f"FAIL {name}: no versions")
            failed = True
            continue
        for v in vs:
            problems = verify_version(c, v)
            alias = [
                a
                for a, ver in c.get_registered_model(name).aliases.items()
                if ver == v.version
            ]
            print(
                f"{'FAIL' if problems else 'OK  '} {name} v{v.version} run={v.run_id[:8]} aliases={alias} {problems or ''}"
            )
            failed |= bool(problems)
    return 1 if failed else 0


def cmd_sync_evidence(c, args):
    """Attach real evaluation metrics + checkpoint provenance to each registry version's run (idempotent)."""
    for name in MODELS:
        for v in versions(c, name) if get_model(c, name) else []:
            if v.tags.get("candidate") == "true":
                continue  # candidates carry their own evaluation, never the historical report
            metrics = report_metrics(name)
            md5 = checkpoint_md5(MODELS[name][1])
            run = c.get_run(v.run_id)
            for key, value in metrics.items():
                if key not in run.data.metrics:
                    c.log_metric(v.run_id, key, value)
            tags = {
                "evidence.report": MODELS[name][0],
                "evidence.checkpoint": MODELS[name][1],
                # test_* values below were copied from the repository's evaluation report, not measured by this run.
                "evidence.origin": "historical_import_from_test_report",
                "run_kind": "historical_registry",
                "metrics_origin": "historical_import",
            }
            if md5:
                tags["evidence.checkpoint_dvc_md5"] = md5
            for key, value in tags.items():
                if run.data.tags.get(key) != value:
                    c.set_tag(v.run_id, key, value)
            print(f"synced {name} v{v.version}: {len(metrics)} metrics, dvc md5 {md5}")
            original = run.data.tags.get("original_training_run_id")
            if (
                original
            ):  # the genuine training run keeps its own val_* metrics; only classify it
                for key, value in {
                    "run_kind": "historical_training",
                    "metrics_origin": "training",
                }.items():
                    if c.get_run(original).data.tags.get(key) != value:
                        c.set_tag(original, key, value)
    return 0


def cmd_promote(c, args):
    model = c.get_registered_model(args.model)
    version = c.get_model_version(args.model, args.version)
    problems = verify_version(c, version)
    run = c.get_run(version.run_id)
    from src.inference import serving

    if version.tags.get("promotion.eligible") == "false":
        problems.append(
            "flagged not eligible by the evaluation flow: "
            + version.tags.get("promotion.reasons", "")
        )
    if smoke_refusal(c, version.run_id):
        problems.append(smoke_refusal(c, version.run_id))

    problems += serving.verify_checkpoint(
        *serving.version_checkpoint({**run.data.tags, **version.tags})
    )
    primary = PRIMARY.get(args.model)
    if primary and primary not in run.data.metrics:
        problems.append(f"no evaluation metric {primary}; run sync-evidence first")
    if (
        args.min_metric is not None
        and run.data.metrics.get(primary, -1) < args.min_metric
    ):
        problems.append(
            f"{primary}={run.data.metrics.get(primary)} < {args.min_metric}"
        )
    if problems:
        print("REFUSED:", "; ".join(problems))
        return 1
    previous = model.aliases.get(args.alias)
    if (
        args.require_better
        and previous is not None
        and str(previous) != str(args.version)
    ):
        current = c.get_run(
            c.get_model_version(args.model, str(previous)).run_id
        ).data.metrics.get(primary)
        if current is None or run.data.metrics[primary] <= current:
            print(
                f"REFUSED: {primary} {run.data.metrics[primary]} is not better than current {args.alias} v{previous} ({current})"
            )
            return 1
    if str(previous) == str(args.version):
        print(f"{args.model}: {args.alias} already v{previous}")
        return 0
    if previous:
        history = json.loads(model.tags.get(f"history.{args.alias}", "[]"))
        history.append(previous)
        c.set_registered_model_tag(
            args.model, f"history.{args.alias}", json.dumps(history)
        )
    c.set_registered_model_alias(args.model, args.alias, str(args.version))
    c.set_model_version_tag(
        args.model,
        str(args.version),
        f"promoted.{args.alias}",
        time.strftime("%Y-%m-%dT%H:%M:%S"),
    )
    print(f"{args.model}: {args.alias} -> v{args.version} (previous: {previous})")
    return 0


def cmd_rollback(c, args):
    model = c.get_registered_model(args.model)
    history = json.loads(model.tags.get(f"history.{args.alias}", "[]"))
    target = args.to or (history[-1] if history else None)
    if not target:
        print("REFUSED: no previous version recorded")
        return 1
    c.get_model_version(args.model, str(target))
    c.set_registered_model_alias(args.model, args.alias, str(target))
    if not args.to and history:
        history.pop()
        c.set_registered_model_tag(
            args.model, f"history.{args.alias}", json.dumps(history)
        )
    print(f"{args.model}: {args.alias} rolled back to v{target}")
    return 0


def cmd_resolve(c, args):
    from src.inference import serving

    version = c.get_model_version_by_alias(args.model, args.alias)
    checkpoint = serving.version_checkpoint(
        {**c.get_run(version.run_id).data.tags, **version.tags}
    )
    print(
        json.dumps(
            {
                "model": args.model,
                "alias": args.alias,
                "version": version.version,
                "run_id": version.run_id,
                "source": version.source,
                "checkpoint": checkpoint[0],
                "checkpoint_md5": checkpoint[1],
            },
            indent=2,
        )
    )
    return 0


def _version_trace(c, name, version, aliases):
    from src.inference import serving

    run = c.get_run(version.run_id)
    relative, expected = serving.version_checkpoint({**run.data.tags, **version.tags})
    entry = {
        "model": name,
        "version": int(version.version),
        "aliases": aliases,
        "run_id": version.run_id,
        "run_kind": run.data.tags.get("run_kind"),
        "metrics_origin": run.data.tags.get("metrics_origin"),
        "checkpoint": relative,
        "registry_md5": expected,
        "file_md5": None,
        "dvc_lock_md5": None,
    }
    if relative and (ROOT / relative).is_file():
        entry["file_md5"] = serving.file_md5(ROOT / relative)
        entry["dvc_lock_md5"] = serving.lock_md5(relative)
    entry["ok"] = (
        bool(expected)
        and entry["file_md5"] == expected
        and entry["dvc_lock_md5"] in (None, expected)
    )
    return entry


def cmd_trace(c, args):
    failed = False
    for name in MODELS:
        model = get_model(c, name)
        if model is None:
            print(json.dumps({"model": name, "ok": False, "error": "not registered"}))
            failed = True
            continue
        for v in versions(c, name):
            aliases = [
                a for a, ver in model.aliases.items() if str(ver) == str(v.version)
            ]
            entry = _version_trace(c, name, v, aliases)
            failed |= not entry["ok"]
            print(json.dumps(entry))
    return 1 if failed else 0


def cmd_serving_check(c, args):
    """Compare the registry's verified champion checkpoints with those the API serves by default."""
    from src.inference import serving

    try:
        champions = serving.resolve_champions(args.uri)
    except RuntimeError as error:
        print("FAIL champion resolution/verification:", error)
        return 1
    mismatch = False
    for key, info in champions.items():
        default = (ROOT / serving.DEFAULTS[key]).resolve()
        same = (
            Path(info["path"]).resolve() == default
            or serving.file_md5(default) == info["md5"]
        )
        mismatch |= not same
        print(
            f"{'OK  ' if same else 'DIFF'} {key}: champion {info['model']} v{info['version']} -> {Path(info['path']).relative_to(ROOT).as_posix()}"
            f" (default served: {serving.DEFAULTS[key]})"
        )
    return 1 if mismatch else 0


def cmd_register_candidate(c, args):
    """Register a freshly trained candidate checkpoint as a NEW version (never sets an alias)."""
    from src.common import params as P
    from src.inference import serving

    checkpoint = Path(args.checkpoint)
    if args.model not in MODELS:
        print("REFUSED: unknown model")
        return 1
    try:
        P.assert_not_historical(checkpoint)
    except PermissionError as error:
        print("REFUSED: not a candidate checkpoint:", error)
        return 1
    if not checkpoint.is_file():
        print("REFUSED: checkpoint missing")
        return 1
    relative = checkpoint.resolve().relative_to(ROOT).as_posix()
    md5 = serving.file_md5(checkpoint)
    run = c.get_run(args.run_id)
    if smoke_refusal(c, args.run_id):
        print("REFUSED:", smoke_refusal(c, args.run_id))
        return 1
    for existing in versions(c, args.model) if get_model(c, args.model) else []:
        if existing.run_id == args.run_id:  # idempotent: one version per run
            print(f"already registered: {args.model} v{existing.version} (run {args.run_id})")
            return 0
    if relative.startswith("candidates/"):
        problems = serving.verify_checkpoint(relative, md5)
        if problems:
            print("REFUSED:", "; ".join(problems))
            return 1
    if run.data.tags.get("checkpoint.md5") not in (None, md5):
        print("REFUSED: run checkpoint.md5 tag differs from the file")
        return 1
    c.set_tag(args.run_id, "checkpoint.path", relative)
    c.set_tag(args.run_id, "checkpoint.md5", md5)
    if args.report:
        report = json.loads((ROOT / args.report).read_text(encoding="utf-8"))
        mapping = {
            "accuracy": "test_accuracy",
            "macro_precision": "test_macro_precision",
            "macro_recall": "test_macro_recall",
            "macro_f1": "test_macro_f1",
            "precision": "test_precision",
            "recall": "test_recall",
            "map50": "test_map50",
            "map50_95": "test_map50_95",
        }
        for key, value in report.items():
            if key in mapping:
                c.log_metric(args.run_id, mapping[key], float(value))
        c.set_tag(args.run_id, "evidence.origin", "post_training_test_evaluation")
        c.set_tag(args.run_id, "evidence.report", args.report)
    if get_model(c, args.model) is None:  # fresh smoke/temporary registries start empty
        c.create_registered_model(args.model)
    version = c.create_model_version(
        args.model,
        source=f"runs:/{args.run_id}/{args.artifact_path}",
        run_id=args.run_id,
        tags={"checkpoint.path": relative, "checkpoint.md5": md5, "candidate": "true"},
    )
    print(
        f"registered {args.model} v{version.version} (candidate, no alias); promote with: promote {args.model} {version.version}"
    )
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--uri", default=DEFAULT_URI)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("verify").set_defaults(fn=cmd_verify)
    sub.add_parser("sync-evidence").set_defaults(fn=cmd_sync_evidence)
    p = sub.add_parser("promote")
    p.set_defaults(fn=cmd_promote)
    p.add_argument("model")
    p.add_argument("version")
    p.add_argument("--alias", default=ALIAS)
    p.add_argument(
        "--min-metric",
        type=float,
        default=None,
        help="minimum value of the primary test metric",
    )
    p.add_argument(
        "--require-better",
        action="store_true",
        help="refuse unless the primary test metric beats the current alias",
    )
    p = sub.add_parser("rollback")
    p.set_defaults(fn=cmd_rollback)
    p.add_argument("model")
    p.add_argument("--alias", default=ALIAS)
    p.add_argument("--to", default=None)
    sub.add_parser("trace").set_defaults(fn=cmd_trace)
    sub.add_parser("serving-check").set_defaults(fn=cmd_serving_check)
    p = sub.add_parser("register-candidate")
    p.set_defaults(fn=cmd_register_candidate)
    p.add_argument("model")
    p.add_argument("--run-id", required=True)
    p.add_argument("--checkpoint", required=True)
    p.add_argument(
        "--report", default=None, help="test_metrics.json of the candidate evaluation"
    )
    p.add_argument("--artifact-path", default="checkpoints")
    p = sub.add_parser("resolve")
    p.set_defaults(fn=cmd_resolve)
    p.add_argument("model")
    p.add_argument("--alias", default=ALIAS)
    args = parser.parse_args(argv)
    return args.fn(client(args.uri), args)


if __name__ == "__main__":
    sys.exit(main())
