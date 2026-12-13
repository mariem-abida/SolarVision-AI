"""Deliberate retraining of ONE model as a *candidate* (entry point for Continuous Training).

Nothing here touches the historical checkpoints: the ``candidate`` profile writes under
``candidates/<id>/`` and params.assert_not_historical blocks any path that would overwrite them.
The run is tracked in MLflow (tags run_kind=candidate), evaluated on the test split, described by a
versioned manifest, and optionally registered as a NEW registry version without alias.
Promotion stays a separate, gated step. The same steps are orchestrated by src/orchestration (Prefect).

  python scripts/retrain.py --model resnet18 --candidate-id 2026-12-ct1 --confirm-retrain [--epochs 15] [--register]
Models: resnet18 | vit | panel | defect.   Use scripts/pipeline_smoke.py to check the wiring cheaply.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.mlops import candidate  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", choices=sorted(candidate.MODELS), required=True)
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--confirm-retrain", action="store_true", help="required: acknowledges a long GPU training run")
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument("--register", action="store_true", help="register as a new registry version (no alias)")
    args = parser.parse_args()
    if not args.confirm_retrain:
        sys.exit("Refusing to retrain without --confirm-retrain.")
    overrides = {}
    if args.epochs:
        task = candidate.MODELS[args.model][3]
        overrides = {task: {"epochs": args.epochs}}
    ctx = candidate.Context(args.model, "candidate", args.candidate_id, overrides)
    if ctx.root.exists() and not ctx.manifest.is_file():
        sys.exit(f"{ctx.root} exists but has no manifest (interrupted run?); choose a new --candidate-id")
    before = candidate.historical_fingerprints()
    result = candidate.train(ctx)
    candidate.evaluate(ctx)
    run_id = candidate.find_run(ctx)
    if run_id is None:
        sys.exit("no MLflow run tagged with this candidate id")
    manifest = candidate.write_manifest(ctx, run_id)
    if candidate.historical_fingerprints() != before:
        sys.exit("CRITICAL: a historical checkpoint changed during candidate training")
    print(json.dumps({"candidate": args.candidate_id, "train": result["status"], "checkpoint": manifest["checkpoint"],
                      "report": manifest["report"], "manifest": ctx.manifest.relative_to(ROOT).as_posix(),
                      "historical_checkpoints_unchanged": True}, indent=2))
    if args.register:
        print("registered as version", candidate.register(ctx, run_id))


if __name__ == "__main__":
    main()
