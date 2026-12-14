"""Shared building blocks for the Prefect flows: configuration, errors, locks, fault injection, logging."""

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[2]
PREFECT_HOME = ROOT / ".prefect"
API_URL = os.getenv("SOLARVISION_PREFECT_API_URL", "http://127.0.0.1:4200/api")
UI_URL = API_URL.removesuffix("/api")


def state_dir():
    path = Path(os.getenv("SOLARVISION_STATE_DIR", PREFECT_HOME / "state"))
    path.mkdir(parents=True, exist_ok=True)
    return path


class TransientError(RuntimeError):
    """Worth retrying: lock contention, temporarily unreachable/locked tracking store, ..."""


class PermanentError(RuntimeError):
    """Never retried and stops dependent work: bad/missing data, refused policy, corrupted checkpoint."""


class LockBusy(PermanentError):
    """Another conflicting execution holds the lock (fail fast, never queue silently)."""


def retry_settings():
    """Retry count/delays for transient errors, configurable through the environment."""
    retries = int(os.getenv("SOLARVISION_TASK_RETRIES", "2"))
    delays = [float(x) for x in os.getenv("SOLARVISION_RETRY_DELAYS", "5,20").split(",") if x.strip()]
    return retries, delays


def retry_only_transient(task, task_run, state):
    """Prefect ``retry_condition_fn``: only TransientError is worth another attempt."""
    try:
        state.result()
    except TransientError:
        return True
    except BaseException:  # noqa: BLE001 - everything else is permanent by definition
        return False
    return False


def log_event(logger, event, **fields):
    """Structured (JSON) log line; the Prefect UI keeps it as the message."""
    logger.info(json.dumps({"event": event, **fields}, default=str, sort_keys=True))


# ---- fault injection (test hook; inert unless SOLARVISION_FAULTS is set) -------------------------------
def maybe_fail(point):
    """SOLARVISION_FAULTS='{"register": {"kind": "transient", "times": 1, "token": "t1"}}'."""
    raw = os.getenv("SOLARVISION_FAULTS")
    if not raw:
        return
    spec = json.loads(raw).get(point)
    if not spec:
        return
    counter = state_dir() / f"fault-{point}-{spec.get('token', 'default')}.count"
    done = int(counter.read_text()) if counter.is_file() else 0
    if done >= int(spec.get("times", 1)):
        return
    counter.write_text(str(done + 1))
    message = f"injected {spec.get('kind', 'transient')} fault at '{point}' ({done + 1}/{spec.get('times', 1)})"
    raise (TransientError if spec.get("kind", "transient") == "transient" else PermanentError)(message)


# ---- exclusive execution ------------------------------------------------------------------------------
def lock_path(name):
    folder = state_dir() / "locks"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{name}.lock"


def _holder_alive(info):
    pid = info.get("pid")
    if not pid or not psutil.pid_exists(pid):
        return False
    try:
        return abs(psutil.Process(pid).create_time() - info.get("proc_start", 0)) < 2
    except psutil.Error:
        return False


@contextmanager
def exclusive(name, owner):
    """Cross-process mutual exclusion. Re-entrant for the same ``owner`` (parent pipeline -> sub-flows);
    stale locks of dead processes are reclaimed; a live conflicting holder raises LockBusy immediately."""
    path = lock_path(name)
    me = {"pid": os.getpid(), "proc_start": psutil.Process().create_time(), "owner": owner, "since": time.time()}
    acquired = False
    for _ in range(3):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w") as handle:
                json.dump(me, handle)
            acquired = True
            break
        except FileExistsError:
            try:
                info = json.loads(path.read_text())
            except (OSError, ValueError):
                info = {}
            if info.get("owner") == owner:
                break  # re-entrant: a parent flow of the same execution already holds it
            if not _holder_alive(info):
                path.unlink(missing_ok=True)  # stale lock from a crashed process
                continue
            raise LockBusy(f"'{name}' is held by execution {info.get('owner')} (pid {info.get('pid')})") from None
    else:
        raise LockBusy(f"could not acquire '{name}'")
    try:
        yield
    finally:
        if acquired:
            path.unlink(missing_ok=True)
