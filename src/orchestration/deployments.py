"""Create/refresh the Prefect work pool and the SolarVision deployments (idempotent).

  python -m src.orchestration.deployments            # (re)create everything
  python -m src.orchestration.deployments --check    # verify pool, deployments and schedules (exit 1 on drift)

Expensive retraining is never scheduled by default: the schedules of `controlled-retraining` and of the
Continuous Training deployments exist but are INACTIVE until someone explicitly activates them.
"""

import argparse
import asyncio
import sys
from pathlib import Path

from prefect import flow
from prefect.client.orchestration import get_client
from prefect.client.schemas.actions import DeploymentScheduleCreate
from prefect.client.schemas.schedules import CronSchedule

ROOT = Path(__file__).resolve().parents[2]
POOL = "solarvision-local"
ENTRY = "src/orchestration/flows.py"
CT_ENTRY = "src/orchestration/ct_flows.py"
CT_FLOWS = {"continuous_training_flow", "ct_data_watch_flow", "drift_watch_flow"}
INACTIVE_ALWAYS = {"controlled-retraining", "ct-new-data-watch", "drift-watch"}

DEPLOYMENTS = {
    # name: (flow function, parameters, schedule cron | None, schedule active, description)
    "ml-pipeline-manual": ("ml_pipeline_flow", {"profile": "smoke", "model": "resnet18"}, None, False,
                           "End-to-end pipeline, manual. Default = smoke wiring check; profile=full needs confirm_full + run_id."),
    "data-check-scheduled": ("data_preparation_flow", {"profile": "smoke"}, "0 */6 * * *", True,
                             "Verification-only data preparation (DVC status, integrity, quality) every 6 hours."),
    "controlled-retraining": ("ml_pipeline_flow", {"profile": "full", "model": "resnet18", "confirm_full": False}, "0 3 * * 0", False,
                              "Full candidate retraining. Schedule DISABLED by default and confirm_full=False: explicit trigger only."),
    "continuous-training": ("continuous_training_flow", {"trigger": "manual", "profile": "smoke", "model": "resnet18"}, None, False,
                            "One Continuous Training cycle for one trigger (manual/new_data/schedule/performance_degradation/drift_signal). Default smoke."),
    "ct-new-data-watch": ("ct_data_watch_flow", {"profile": "smoke", "model": "resnet18"}, "15 * * * *", False,
                          "Hourly new-data detection that fires a CT event. Schedule INACTIVE by default."),
    "drift-watch": ("drift_watch_flow", {"domain": "classify", "confirm_full": False}, "*/15 * * * *", False,
                    "Phase 9: emits a CT event only when monitoring drift is CONFIRMED over several windows. Schedule INACTIVE by default; full training still needs confirm_full."),
}


def _flow(name):
    return flow.from_source(source=str(ROOT), entrypoint=f"{CT_ENTRY if name in CT_FLOWS else ENTRY}:{name}")


async def ensure_pool():
    async with get_client() as client:
        try:
            await client.read_work_pool(POOL)
        except Exception:  # noqa: BLE001 - not found
            from prefect.client.schemas.actions import WorkPoolCreate

            await client.create_work_pool(WorkPoolCreate(name=POOL, type="process", description="SolarVision local process pool"))


def deploy_all():
    asyncio.run(ensure_pool())
    ids = {}
    for name, (fn, params, cron, active, description) in DEPLOYMENTS.items():
        schedules = [DeploymentScheduleCreate(schedule=CronSchedule(cron=cron, timezone="UTC"), active=active)] if cron else None
        ids[name] = _flow(fn).deploy(
            name=name, work_pool_name=POOL, parameters=params, schedules=schedules, description=description,
            job_variables={"env": {"PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"}}, build=False, push=False, print_next_steps=False)
    return ids


async def check():
    problems, report = [], {}
    async with get_client() as client:
        try:
            await client.read_work_pool(POOL)
        except Exception:  # noqa: BLE001
            return [f"work pool {POOL} missing"], {}
        existing = {d.name: d for d in await client.read_deployments()}
        for name, (fn, params, cron, active, _) in DEPLOYMENTS.items():
            dep = existing.get(name)
            if dep is None:
                problems.append(f"deployment {name} missing")
                continue
            schedules = [(s.schedule.cron, s.active) for s in dep.schedules]
            report[name] = {"pool": dep.work_pool_name, "parameters": dep.parameters, "schedules": schedules}
            if dep.work_pool_name != POOL:
                problems.append(f"{name}: wrong pool {dep.work_pool_name}")
            if cron and (cron, active) not in schedules:
                problems.append(f"{name}: expected schedule {(cron, active)}, found {schedules}")
            if not cron and schedules:
                problems.append(f"{name}: unexpected schedule {schedules}")
            if name in INACTIVE_ALWAYS and any(a for _, a in schedules):
                problems.append(f"{name} schedule must stay inactive")
    return problems, report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        problems, report = asyncio.run(check())
        import json

        print(json.dumps(report, indent=2, default=str))
        for problem in problems:
            print("DRIFT:", problem)
        sys.exit(1 if problems else 0)
    print({name: str(value) for name, value in deploy_all().items()})


if __name__ == "__main__":
    main()
