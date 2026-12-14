"""Final integrated STAGING environment on the local Kind cluster (context kind-solarvision ONLY, never the `solarvision` namespace).

  python scripts/k8s_final.py build            # docker build -f Dockerfile.mlops (Prefect/MLflow/exporter/registry-API image)
  python scripts/k8s_final.py deploy           # load image, apply kubernetes/platform, seed the registry COPY once, wait for rollouts, refresh monitoring config
  python scripts/k8s_final.py status|check     # every service really answers (through temporary 127.0.0.1 port-forwards); exit 1 otherwise
  python scripts/k8s_final.py promote-test     # promotion + rollback of a smoke candidate down to the REAL registry-mode API pod (isolated registry copy)
  python scripts/k8s_final.py down             # scale the platform to 0 (PVCs, registry copy, ledger and candidates are kept)

The real mlflow.db is only READ to create the in-cluster copy (first deploy). Smoke candidates are never eligible for the real champion:
the promotion test uses a lenient policy file that exists only inside the isolated copy and is labelled scope=test in the CT ledger.
"""

import contextlib
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.mlops import release, sandbox  # noqa: E402

CONTEXT, NODE, CLUSTER = "kind-solarvision", "solarvision-control-plane", "solarvision"
APP_NS, MON_NS = "solarvision-staging", "solarvision-monitoring"
PLATFORM = ["prefect-server", "mlflow", "prefect-worker", "pipeline-exporter", "solarvision-api-registry"]
NAME = "SolarVision-ResNet18-PVF10"


def run(*cmd, check=True, timeout=600, stdin=None, binary=False):
    done = subprocess.run(cmd, capture_output=True, text=not binary, encoding=None if binary else "utf-8", errors=None if binary else "replace", timeout=timeout, input=stdin)
    if check and done.returncode:
        err = done.stderr if not binary else done.stderr.decode("utf-8", "replace")
        raise SystemExit(f"{' '.join(str(c) for c in cmd[:5])} failed: {err[-700:]}")
    return done


def kubectl(*args, **kw):
    return run("kubectl", "--context", CONTEXT, *args, **kw)


def guard():
    contexts = run("kubectl", "config", "get-contexts", "-o", "name").stdout.split()
    if CONTEXT not in contexts:
        raise SystemExit(f"context {CONTEXT} not found: only the local Kind cluster is supported")


def version():
    return release.worktree_identity()["version"]


def image_tag():
    found = [line.split()[0] for line in run("docker", "images", "--format", "{{.Repository}}:{{.Tag}}").stdout.splitlines() if line.startswith("solarvision-mlops:") and ":dev" not in line]
    expected = f"solarvision-mlops:{version()}"
    return expected if expected in found else (found[0] if found else expected)


def build():
    tag = f"solarvision-mlops:{version()}"
    run("docker", "build", "-f", "Dockerfile.mlops", "--build-arg", f"APP_VERSION={version()}", "--build-arg", f"GIT_SHA={release.worktree_identity()['git_sha']}", "-t", tag, ".", timeout=1800)
    print("built", tag)


def load_image(tag):
    name, version_ = tag.split(":")
    present = run("docker", "exec", NODE, "crictl", "images", check=False).stdout
    if any(name in line and version_ in line for line in present.splitlines()):
        print("image already present in the Kind node")
        return
    archive = Path(tempfile.mkdtemp(prefix="sv-mlops-img-")) / "image.tar"
    run("docker", "save", "-o", str(archive), tag, timeout=900)
    try:
        with open(archive, "rb") as handle:
            done = subprocess.run(["docker", "exec", "-i", NODE, "ctr", "-n", "k8s.io", "images", "import", "--no-unpack", "-"], stdin=handle, capture_output=True, timeout=900)
    finally:
        archive.unlink(missing_ok=True)
    if done.returncode:
        run("kind", "load", "docker-image", tag, "--name", CLUSTER, timeout=900)


def render(tag):
    folder = ROOT / ".deploy" / "platform-overlay"
    folder.mkdir(parents=True, exist_ok=True)
    name, version_ = tag.split(":")
    (folder / "kustomization.yaml").write_text(json.dumps({"apiVersion": "kustomize.config.k8s.io/v1beta1", "kind": "Kustomization", "resources": ["../../kubernetes/platform"],
                                                          "images": [{"name": "solarvision-mlops", "newTag": version_}]}), encoding="utf-8")
    done = run("kubectl", "kustomize", "--load-restrictor=LoadRestrictionsNone", str(folder))
    return done.stdout


def seed_registry():
    """Create the in-cluster registry COPY once (never overwrites a persisted one). The real mlflow.db is opened read-only."""
    pod = kubectl("-n", APP_NS, "get", "pod", "-l", "app=mlflow", "-o", "jsonpath={.items[0].metadata.name}").stdout.strip()
    exists = kubectl("-n", APP_NS, "exec", pod, "--", "sh", "-c", "test -f /data/mlflow/registry.db && echo yes || echo no", check=False).stdout.strip()
    if exists == "yes":
        print("registry copy already present in the cluster: kept as is")
        return
    work = Path(tempfile.mkdtemp(prefix="sv-registry-seed-"))
    uri, artifacts = sandbox.registry_copy(work)
    database = work / "registry.db"
    connection = sqlite3.connect(database)
    for (experiment_id,) in connection.execute("select experiment_id from experiments").fetchall():
        connection.execute("update experiments set artifact_location=? where experiment_id=?", (f"file:///data/mlflow/artifacts/{experiment_id}", experiment_id))
    connection.commit()
    connection.execute("pragma wal_checkpoint(truncate)")
    connection.close()
    # `kubectl cp` reads "C:\..." as pod:path, so copy from inside the working folder with a relative name.
    subprocess.run(["kubectl", "--context", CONTEXT, "-n", APP_NS, "cp", "registry.db", f"{pod}:/data/mlflow/registry.db.part"], cwd=work, check=True, capture_output=True, timeout=300)
    kubectl("-n", APP_NS, "exec", pod, "--", "sh", "-c", "mkdir -p /data/mlflow/artifacts && mv /data/mlflow/registry.db.part /data/mlflow/registry.db")
    shutil.rmtree(work, ignore_errors=True)
    print("registry copy seeded into the cluster (champions + evidence tags; real mlflow.db untouched)")


def wait_rollouts(names, namespace=APP_NS, timeout=420):
    for name in names:
        done = kubectl("-n", namespace, "rollout", "status", f"deployment/{name}", f"--timeout={timeout}s", check=False, timeout=timeout + 30)
        print(f"  {name}: {(done.stdout or done.stderr).strip().splitlines()[-1] if (done.stdout or done.stderr).strip() else done.returncode}", flush=True)
        if done.returncode:
            logs = kubectl("-n", namespace, "logs", f"deployment/{name}", "--tail=25", check=False).stdout
            raise SystemExit(f"{name} did not become ready\n{logs}")


def deploy():
    guard()
    tag = image_tag()
    print("image", tag)
    if run("docker", "image", "inspect", tag, check=False).returncode:
        raise SystemExit(f"{tag} not built: run `python scripts/k8s_final.py build`")
    load_image(tag)
    kubectl("apply", "-f", "-", stdin=render(tag))
    # MLflow waits for the seeded copy; the pod must exist first.
    kubectl("-n", APP_NS, "rollout", "status", "deployment/mlflow", "--timeout=20s", check=False)
    for _ in range(40):
        phase = kubectl("-n", APP_NS, "get", "pod", "-l", "app=mlflow", "-o", "jsonpath={.items[0].status.phase}", check=False).stdout.strip()
        if phase == "Running":
            break
        time.sleep(3)
    seed_registry()
    wait_rollouts(["prefect-server", "mlflow", "prefect-worker", "pipeline-exporter", "solarvision-api-registry"])
    refresh_monitoring()
    print("integrated staging ready")


def refresh_monitoring():
    run(sys.executable, str(ROOT / "scripts" / "k8s_monitoring.py"), "deploy", timeout=900)
    kubectl("-n", MON_NS, "rollout", "restart", "deployment/prometheus")
    wait_rollouts(["prometheus"], MON_NS, 180)


@contextlib.contextmanager
def forward(namespace, service, remote):
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen(["kubectl", "--context", CONTEXT, "-n", namespace, "port-forward", f"svc/{service}", f"{port}:{remote}", "--address", "127.0.0.1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout=1):
                break
            time.sleep(0.5)
        yield f"http://127.0.0.1:{port}"
    finally:
        proc.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=10)


def exec_worker(*args, timeout=900, check=True):
    return kubectl("-n", APP_NS, "exec", "deployment/prefect-worker", "--", *args, timeout=timeout, check=check)


def check(verbose=True):
    guard()
    results = {}

    def record(name, ok, detail=""):
        results[name] = {"ok": bool(ok), "detail": detail}
        if verbose:
            print(f"{'OK  ' if ok else 'DOWN'} {name:34} {detail}", flush=True)

    for namespace, names in ((APP_NS, ["solarvision-api", "solarvision-frontend", *PLATFORM]), (MON_NS, ["prometheus", "alertmanager", "alert-sink", "grafana"])):
        items = json.loads(kubectl("-n", namespace, "get", "deployments", "-o", "json").stdout)["items"]
        ready = {i["metadata"]["name"]: i.get("status", {}).get("readyReplicas", 0) for i in items}
        for name in names:
            record(f"pod:{namespace}/{name}", ready.get(name, 0) >= 1, f"ready={ready.get(name, 0)}")
    pvcs = json.loads(kubectl("-n", APP_NS, "get", "pvc", "-o", "json").stdout)["items"]
    record("pvc:staging", pvcs and all(p["status"]["phase"] == "Bound" for p in pvcs), f"{len(pvcs)} bound")
    with forward(APP_NS, "prefect-server", 4200) as prefect, forward(APP_NS, "mlflow", 5000) as mlflow, forward(APP_NS, "solarvision-api-registry", 8000) as registry_api, \
            forward(APP_NS, "solarvision-api", 8000) as api, forward(APP_NS, "pipeline-exporter", 9108) as exporter, forward(MON_NS, "prometheus", 9090) as prom:
        for name, url in (("prefect-server", f"{prefect}/api/health"), ("mlflow", f"{mlflow}/health"), ("api(local-mode)", f"{api}/ready"), ("api(registry-mode)", f"{registry_api}/ready")):
            with contextlib.suppress(httpx.HTTPError):
                record(f"http:{name}", httpx.get(url, timeout=10).status_code == 200, url.split("/", 3)[-1])
                continue
            record(f"http:{name}", False, "no answer")
        with contextlib.suppress(httpx.HTTPError):
            version_ = httpx.get(f"{registry_api}/version", timeout=10).json()
            models = version_.get("models", {})
            record("registry-api serves champions", version_.get("model_source") == "registry" and len(models) == 3, json.dumps({k: (v.get("version"), (v.get("md5") or "")[:8]) for k, v in models.items()}))
        with contextlib.suppress(httpx.HTTPError):
            text = httpx.get(f"{exporter}/metrics", timeout=15).text
            sources = {line.split('source="')[1].split('"')[0]: line.split()[-1] for line in text.splitlines() if line.startswith("solarvision_exporter_source_up")}
            # ct_ledger is created by the first CT event: absent before it is not an outage.
            record("exporter sources up", sources.get("prefect") == "1.0" and sources.get("registry") == "1.0", json.dumps(sources))
        with contextlib.suppress(httpx.HTTPError, KeyError):
            for _ in range(12):
                targets = httpx.get(f"{prom}/api/v1/targets", timeout=15).json()["data"]["activeTargets"]
                if all(t["health"] == "up" for t in targets):
                    break
                time.sleep(5)
            record("prometheus targets", all(t["health"] == "up" for t in targets), ", ".join(f"{t['labels']['job']}={t['health']}" for t in targets))
    for host, port, label in (("mlflow", 5000, "mlflow"), ("prefect-server", 4200, "prefect-server"), ("pipeline-exporter", 9108, "exporter"), ("solarvision-api", 8000, "api"), ("solarvision-api-registry", 8000, "api-registry"),
                              ("prometheus.solarvision-monitoring.svc.cluster.local", 9090, "prometheus(cross-ns)")):
        path = "/health" if port in (5000,) else "/api/health" if port == 4200 else "/metrics" if port in (9108, 9090) and label == "exporter" else "/-/healthy" if port == 9090 else "/health"
        done = exec_worker("python", "-c", f"import httpx;print(httpx.get('http://{host}:{port}{path}',timeout=8).status_code)", check=False)
        record(f"dns+port from worker:{label}", done.stdout.strip() == "200", done.stdout.strip() or done.stderr.strip()[-80:])
    ok = all(r["ok"] for r in results.values())
    print("ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED")
    return ok, results


def down():
    guard()
    for name in PLATFORM:
        kubectl("-n", APP_NS, "scale", f"deployment/{name}", "--replicas=0")
    print("platform scaled to 0 (PVCs kept)")


LENIENT_POLICY = {"champion_alias": "champion", "require_beating_champion": False, "smoke_is_never_eligible": False,
                  "models": {m: {"metric": "test_macro_f1" if m in ("resnet18", "vit") else "test_map50", "floor": 0.0, "min_delta": 0.0} for m in ("resnet18", "vit", "panel", "defect")}}


DRIVER = r"""
import json, os, shutil, sqlite3, subprocess, sys, time
from pathlib import Path

REGISTRY = "sqlite:////data/mlflow/registry.db"
NAME = "SolarVision-ResNet18-PVF10"
subprocess.run([sys.executable, "scripts/make_ci_data.py"], check=True, stdout=subprocess.DEVNULL)
tag = time.strftime("%H%M%S")
candidate = "k8s-" + tag
# Controlled-retraining entry point (src/mlops/candidate.py via scripts/retrain.py) on the tiny isolated dataset:
# the Prefect/CT orchestration of the same steps is proven separately (verify_orchestration / verify_cicd).
overrides = {"paths": {"mlflow_uri": REGISTRY, "mlflow_artifacts": "/data/mlflow/artifacts", "pvf10_grouped": ".smoke/data/pvf10_grouped"},
             "classification": {"epochs": 1, "batch_size": 4, "patience": 1}}
os.environ.pop("SOLARVISION_PROFILE", None)
os.environ["SOLARVISION_MLFLOW_URI"] = REGISTRY
from src.mlops import candidate as cand
ctx = cand.Context("resnet18", "candidate", candidate, overrides)
before = cand.historical_fingerprints()
try:
    result = cand.train(ctx)
    cand.evaluate(ctx)
    run_id = cand.find_run(ctx)
    manifest = cand.write_manifest(ctx, run_id)
    assert cand.historical_fingerprints() == before, "historical checkpoint changed"
    print("REGISTERED", cand.register(ctx, run_id))
except cand.StepError as error:
    print("TRAIN_FAILED", error, getattr(error, "tail", "")[-1500:]); sys.exit(2)
env = dict(os.environ)
with sqlite3.connect("file:/data/mlflow/registry.db?mode=ro", uri=True) as db:
    version = str(db.execute("select max(cast(version as integer)) from model_versions where name=?", (NAME,)).fetchone()[0])
promote = subprocess.run([sys.executable, "-m", "src.mlops.registry", "--uri", REGISTRY, "promote", NAME, version], env=env, capture_output=True, text=True)
print("PROMOTE_EXIT=%d" % promote.returncode); print((promote.stdout + promote.stderr)[-800:])
print("RESULT=" + json.dumps({"status": "promoted" if promote.returncode == 0 else "refused", "version": version, "candidate": candidate}))
"""


def served_md5(base):
    return httpx.get(f"{base}/version", timeout=15).json()["models"]["classifier"]


def promote_test():
    """Smoke candidate -> promotion in the in-cluster registry copy -> rollout of the registry-mode API -> real inference -> rollback -> verify."""
    guard()
    proof = {"scope": "test", "note": "smoke candidate trained 1 epoch on synthetic noise: a deployment-wiring proof, not model quality"}
    with forward(APP_NS, "solarvision-api-registry", 8000) as base:
        before = served_md5(base)
        proof["champion_before"] = {"version": before.get("version"), "md5": before.get("md5")}
        driver = DRIVER
        done = kubectl("-n", APP_NS, "exec", "-i", "deployment/prefect-worker", "--", "python", "-", stdin=driver, timeout=1800, check=False)
        line = next((entry for entry in done.stdout.splitlines() if entry.startswith("RESULT=")), None)
        proof["ct_exit"] = done.returncode
        if not line:
            proof["ct_tail"] = (done.stdout + done.stderr)[-4500:]
            return proof, False
        result = json.loads(line[7:])
        proof["ct_result"] = {k: result.get(k) for k in ("status", "outcome", "version", "eligible", "reasons", "previous_champion", "event_id") if k in result}
        kubectl("-n", APP_NS, "rollout", "restart", "deployment/solarvision-api-registry")
        wait_rollouts(["solarvision-api-registry"], APP_NS, 420)
    with forward(APP_NS, "solarvision-api-registry", 8000) as base:
        after = served_md5(base)
        proof["champion_after_promotion"] = {"version": after.get("version"), "md5": after.get("md5")}
        proof["promoted_changed_served_model"] = after.get("md5") != before.get("md5")
        proof["inference_after_promotion"] = _infer(base)
        exec_worker("python", "-m", "src.mlops.registry", "--uri", "sqlite:////data/mlflow/registry.db", "rollback", NAME, check=False)
        kubectl("-n", APP_NS, "rollout", "restart", "deployment/solarvision-api-registry")
        wait_rollouts(["solarvision-api-registry"], APP_NS, 420)
    with forward(APP_NS, "solarvision-api-registry", 8000) as base:
        restored = served_md5(base)
        proof["champion_after_rollback"] = {"version": restored.get("version"), "md5": restored.get("md5")}
        proof["inference_after_rollback"] = _infer(base)
    ok = proof["promoted_changed_served_model"] and restored.get("md5") == before.get("md5") and proof["inference_after_promotion"] and proof["inference_after_rollback"]
    return proof, bool(ok)


def _infer(base):
    image = next(iter(sorted((ROOT / "data" / "processed" / "pvf10_grouped" / "test").rglob("*.*"))))
    mime = "image/png" if image.suffix.lower() == ".png" else "image/jpeg"
    response = httpx.post(f"{base}/predict/classify", files={"file": (image.name, image.read_bytes(), mime)}, data={"thermal_confirmed": "true"}, timeout=120)
    return {"status": response.status_code, "class": response.json().get("predicted_class") if response.status_code == 200 else None}


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "status"
    if command == "build":
        build()
    elif command == "deploy":
        deploy()
    elif command in ("status", "check"):
        sys.exit(0 if check()[0] else 1)
    elif command == "promote-test":
        proof, ok = promote_test()
        print(json.dumps(proof, indent=1, default=str))
        sys.exit(0 if ok else 1)
    elif command == "down":
        down()
    else:
        raise SystemExit(__doc__)
