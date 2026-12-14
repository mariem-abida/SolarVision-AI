"""Shared helpers of the local CI/CD tooling (scripts/ci_local.py, cd_build.py, cd_deploy.py).

State is kept in ``.deploy/`` (git-ignored): ``ci-last.json`` (last local CI run), ``images-<version>.json`` (identity of
built images), ``history.jsonl`` (every deployment attempt, rollback and promotion). Nothing here pushes or publishes.
"""

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXCLUDED = ("deliverables/", "output/")  # untracked academic artifacts: never part of a release identity


def deploy_dir(create=True):
    path = Path(os.getenv("SOLARVISION_DEPLOY_DIR", ROOT / ".deploy"))
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def git(*args):
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return done.stdout.strip() if done.returncode == 0 else ""


def worktree_identity():
    """{git_sha, dirty, worktree_hash, version}: the version names the commit and, when the tree has local changes
    (this project has uncommitted work), a short hash of those exact changes, so every build maps to exact sources."""
    sha = git("rev-parse", "--short=12", "HEAD") or "nogit"
    diff = git("diff", "HEAD", "--no-color", "--", ".", *[f":(exclude){p}" for p in EXCLUDED]).replace("\r\n", "\n")
    untracked = [p for p in git("ls-files", "--others", "--exclude-standard").splitlines() if not p.startswith(EXCLUDED)]
    digest = hashlib.sha256(diff.encode("utf-8", "replace"))
    for relative in sorted(untracked):
        digest.update(relative.encode())
        try:
            digest.update((ROOT / relative).read_bytes().replace(b"\r\n", b"\n"))
        except OSError:
            pass
    dirty = bool(diff or untracked)
    short = digest.hexdigest()[:8]
    return {"git_sha": sha, "dirty": dirty, "worktree_hash": short, "version": f"{sha}-wip{short}" if dirty else sha}


def write_json(path, data):
    Path(path).write_text(json.dumps(data, indent=2, sort_keys=True, default=str), encoding="utf-8")


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_ci_last(create=True):
    return read_json(deploy_dir(create) / "ci-last.json")


def ci_gate(identity=None):
    """(ok, reason): a deployment needs a PASSED local CI run recorded for exactly the current sources."""
    identity = identity or worktree_identity()
    ci = read_ci_last()
    if not ci:
        return False, "no local CI run recorded (run scripts/ci_local.py)"
    if ci.get("status") != "passed":
        return False, f"last CI run {ci.get('status')} ({', '.join(s['name'] for s in ci.get('stages', []) if not s['ok'])})"
    if ci.get("version") != identity["version"]:
        return False, f"CI passed for {ci.get('version')} but the sources are now {identity['version']}"
    return True, f"CI passed for {identity['version']}"


def append_history(record):
    record = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **record}
    with open(deploy_dir() / "history.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, default=str) + "\n")
    return record


def read_history(limit=50, create=True):
    path = deploy_dir(create) / "history.jsonl"
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows[-limit:]


def load_image_manifest(version):
    return read_json(deploy_dir() / f"images-{version}.json")
