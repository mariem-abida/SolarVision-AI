"""Run the SAME checks as .github/workflows/ci.yml on this machine and record the result in .deploy/ci-last.json.

  python scripts/ci_local.py                      # all stages
  python scripts/ci_local.py --only quality,backend
  python scripts/ci_local.py --extra-tests path   # also run additional pytest paths (used to prove that a failing test blocks a release)

A deployment (scripts/cd_deploy.py) refuses to run unless the recorded CI run PASSED for exactly the current sources.
Stages are unit/static checks; the real-server integration proof is scripts/verify_orchestration.py / verify_cicd.py.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.mlops import release  # noqa: E402

PY = sys.executable
ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "YOLO_OFFLINE": "true", "HF_HUB_OFFLINE": "1"}


def bun():
    found = shutil.which("bun") or shutil.which("bun.cmd") or shutil.which("bun.exe")
    return [found] if found else None


def stages(extra_tests, python_only):
    out = [
        ("quality", [[PY, "-m", "compileall", "-q", "src", "tests", "scripts"],
                     [PY, "-m", "ruff", "check", "src", "tests", "scripts", "--select", "E4,E7,E9,F63,F7,F82"]], ROOT),
        ("publication", [[PY, "scripts/check_public_snapshot.py"], [PY, "scripts/check_publication_safety.py", "--tracked"]], ROOT),
        ("backend", [[PY, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider", *extra_tests]], ROOT),
        ("dvc", [[PY, "-m", "dvc", "dag"], [PY, "-m", "dvc", "status"]], ROOT),
        ("manifests", [[PY, "scripts/validate_manifests.py"]], ROOT),
    ]
    if not python_only:
        runner = bun()
        if runner:
            out.append(("frontend", [[*runner, "run", "typecheck"], [*runner, "run", "lint"], [*runner, "run", "test:unit"]], ROOT / "frontend"))
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="")
    parser.add_argument("--extra-tests", nargs="*", default=[])
    parser.add_argument("--python-only", action="store_true")
    args = parser.parse_args()
    wanted = {name for name in args.only.split(",") if name}
    identity = release.worktree_identity()
    report = {"version": identity["version"], "git_sha": identity["git_sha"], "dirty": identity["dirty"], "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
              "extra_tests": args.extra_tests, "stages": []}
    for name, commands, cwd in stages(args.extra_tests, args.python_only):
        if wanted and name not in wanted:
            continue
        started, ok, tail = time.time(), True, ""
        for command in commands:
            done = subprocess.run(command, cwd=cwd, env=ENV, capture_output=True, text=True, encoding="utf-8", errors="replace")
            tail = (done.stdout + done.stderr)[-1200:]
            if done.returncode:
                ok = False
                tail = f"$ {' '.join(command)}\n{tail}"
                break
        report["stages"].append({"name": name, "ok": ok, "seconds": round(time.time() - started, 1), "tail": tail})
        print(f"[{'PASS' if ok else 'FAIL'}] {name} ({report['stages'][-1]['seconds']}s)")
        if not ok:
            print(tail)
    report["status"] = "passed" if report["stages"] and all(s["ok"] for s in report["stages"]) else "failed"
    report["partial"] = bool(wanted)  # a partial run can never open the deployment gate
    if wanted:
        report["status"] = "partial-" + report["status"]
    report["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    release.write_json(release.deploy_dir() / "ci-last.json", report)
    print(f"CI {report['status']} for {identity['version']}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
