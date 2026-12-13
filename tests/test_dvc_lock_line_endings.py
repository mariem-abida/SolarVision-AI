"""dvc.lock must describe the bytes Git actually checks out (LF, see .gitattributes).

Regression guard: dependency hashes were once recorded on CRLF working copies, so `dvc status`
reported every source dependency as modified after a fresh clone (Linux CI or `git clone`).
Frozen stages are skipped on purpose: their lock entries describe the code that produced the
historical checkpoints and are never refreshed.
"""

import hashlib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
TEXT_SUFFIXES = {".py", ".yaml", ".yml"}


def _load(name):
    return yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))


def test_text_dependencies_in_dvc_lock_match_checked_out_bytes():
    stages = _load("dvc.yaml")["stages"]
    lock = _load("dvc.lock")["stages"]
    mismatches = []
    for name, spec in stages.items():
        if spec.get("frozen"):
            continue
        for dep in lock.get(name, {}).get("deps", []):
            path = ROOT / dep["path"]
            if path.suffix not in TEXT_SUFFIXES or not path.is_file():
                continue
            data = path.read_bytes()
            assert b"\r\n" not in data, f"{dep['path']} is checked out with CRLF; .gitattributes requires LF"
            if hashlib.md5(data).hexdigest() != dep["md5"]:
                mismatches.append(f"{name}: {dep['path']}")
    assert not mismatches, "dvc.lock out of date for: " + ", ".join(mismatches)
