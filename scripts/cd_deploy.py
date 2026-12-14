"""Controlled deployment of SolarVision images to the LOCAL Kind cluster (no public cluster endpoint, no hosted runner).

Strategy: a hosted GitHub runner cannot reach a Kind cluster on a developer machine, and the API server of Kind must
never be exposed. Deployment is therefore a local, scripted, auditable step (`python scripts/cd_deploy.py ...`) that can
also be run by a self-hosted runner on this machine; it uses the kubeconfig context `kind-solarvision` only.

  deploy   --manifest .deploy/images-<v>.json --env staging [--namespace NS]   gate -> load images -> apply -> rollout -> smoke -> (auto rollback)
  promote  --to production --confirm-production                                  re-deploys EXACTLY the images verified in staging
  rollback --env staging                                                         rollout undo + smoke
  simulate-failure --manifest ... --env staging                                  deploys a deliberately broken API build and proves the rollback
  status / teardown --namespace solarvision-<x>                                  (teardown refuses the production namespace)

Every attempt is appended to .deploy/history.jsonl (version, image ids, steps, smoke results, rollback).
"""

import argparse
import contextlib
import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.mlops import release  # noqa: E402

CONTEXT, NODE, CLUSTER = "kind-solarvision", "solarvision-control-plane", "solarvision"
ENV_NAMESPACE = {"staging": "solarvision-staging", "production": "solarvision"}
DEPLOYMENTS = ("solarvision-api", "solarvision-frontend")
SAMPLE_DIRS = ("data/processed/pvf10_grouped/test", ".smoke/data/pvf10_grouped/test")


def run(*cmd, check=True, timeout=600, stdin=None, text=True):
    done = subprocess.run(cmd, capture_output=True, text=text, encoding="utf-8" if text else None, errors="replace" if text else None, timeout=timeout, input=stdin)
    if check and done.returncode:
        raise RuntimeError(f"{' '.join(str(c) for c in cmd[:4])} failed: {(done.stderr or done.stdout)[-600:]}")
    return done


def kubectl(*args, **kwargs):
    return run("kubectl", "--context", CONTEXT, *args, **kwargs)


# ------------------------------------------------------------------------------------------ images
def load_images(manifest):
    """Make the exact local images available inside the Kind node (docker save | ctr import; `kind load` as fallback)."""
    loaded = []
    for item in manifest["images"].values():
        tag = item["tag"]
        archive = Path(tempfile.mkdtemp(prefix="sv-img-")) / "image.tar"
        run("docker", "save", "-o", str(archive), tag, timeout=900)
        with open(archive, "rb") as handle:
            done = subprocess.run(["docker", "exec", "-i", NODE, "ctr", "-n", "k8s.io", "images", "import", "--no-unpack", "-"], stdin=handle, capture_output=True, timeout=900)
        archive.unlink(missing_ok=True)
        if done.returncode:
            run("kind", "load", "docker-image", tag, "--name", CLUSTER, timeout=900)
        present = run("docker", "exec", NODE, "crictl", "images", check=False).stdout
        name, version = tag.split(":")
        if not any(name in line and version in line for line in present.splitlines()):
            raise RuntimeError(f"{tag} not visible in the Kind node after loading")
        loaded.append(tag)
    return loaded


def overlay(env, namespace, manifest):
    """Per-version kustomization: image tags and identity variables for this exact release."""
    version = manifest["version"]
    folder = release.deploy_dir() / "overlays" / f"{namespace}-{version}"
    folder.mkdir(parents=True, exist_ok=True)
    patches = []
    for name in DEPLOYMENTS:
        ops = [{"op": "add", "path": "/metadata/annotations", "value": {"solarvision/version": version}}]
        for key, value in (("SOLARVISION_APP_VERSION", version), ("SOLARVISION_GIT_SHA", manifest["git_sha"]), ("SOLARVISION_ENVIRONMENT", env)):
            ops.append({"op": "add", "path": "/spec/template/spec/containers/0/env/-", "value": {"name": key, "value": value}})
        patches.append({"target": {"kind": "Deployment", "name": name}, "patch": json.dumps(ops)})
    images = []
    for item in manifest["images"].values():
        image, tag = item["tag"].split(":")
        images.append({"name": image, "newTag": tag})
    document = {"apiVersion": "kustomize.config.k8s.io/v1beta1", "kind": "Kustomization", "resources": [f"../../../kubernetes/overlays/{env}"],
                "namespace": namespace, "images": images, "patches": patches}
    (folder / "kustomization.yaml").write_text(json.dumps(document, indent=2), encoding="utf-8")
    return folder


def current_state(namespace):
    done = kubectl("-n", namespace, "get", "deployments", "-o", "json", check=False)
    if done.returncode:
        return {}
    state = {}
    for item in json.loads(done.stdout)["items"]:
        container = item["spec"]["template"]["spec"]["containers"][0]
        state[item["metadata"]["name"]] = {"image": container["image"], "revision": item["metadata"]["annotations"].get("deployment.kubernetes.io/revision"),
                                          "ready": item.get("status", {}).get("readyReplicas", 0), "version": item["metadata"]["annotations"].get("solarvision/version")}
    return state


# ---------------------------------------------------------------------------------------------- smoke
def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextlib.contextmanager
def forward(namespace, service, remote):
    port = free_port()
    proc = subprocess.Popen(["kubectl", "--context", CONTEXT, "-n", namespace, "port-forward", f"svc/{service}", f"{port}:{remote}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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


def get(url, timeout=15):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except OSError as error:
        return 0, str(error).encode()


def sample_image():
    for relative in SAMPLE_DIRS:
        folder = ROOT / relative
        if folder.is_dir():
            for path in sorted(folder.rglob("*")):
                if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
                    return path
    return None


def multipart(path, fields):
    boundary = uuid.uuid4().hex
    body = b""
    for key, value in fields.items():
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
    body += f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
    body += path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def smoke(namespace, env, expected_version, require_inference=True):
    """Post-deployment checks against what is REALLY served: probes, identity, dashboard, real inference, frontend."""
    results = {}
    with forward(namespace, "solarvision-api", 8000) as base:
        deadline = time.time() + 120
        while time.time() < deadline and get(base + "/ready")[0] != 200:
            time.sleep(3)
        results["health"] = get(base + "/health")[0]
        results["ready"] = get(base + "/ready")[0]
        status, body = get(base + "/version")
        if status == 200:
            served = json.loads(body)
            results["served_version"] = served["app_version"]
            results["served_environment"] = served["environment"]
            results["version_ok"] = served["app_version"] == expected_version and served["environment"] == env
        else:  # builds that predate the /version endpoint cannot report an identity
            results["served_version"] = None
            results["version_ok"] = None
        status, body = get(base + "/dashboard")
        results["dashboard"] = status
        sample = sample_image()
        if sample:
            data, content_type = multipart(sample, {"thermal_confirmed": "true"})
            request = urllib.request.Request(base + "/predict/classify", data=data, headers={"Content-Type": content_type})
            try:
                with urllib.request.urlopen(request, timeout=120) as response:
                    results["inference"] = response.status
                    results["prediction"] = json.loads(response.read()).get("predicted_class")
            except urllib.error.HTTPError as error:
                results["inference"] = error.code
        else:
            results["inference"] = None
    with forward(namespace, "solarvision-frontend", 8081) as base:
        results["frontend"] = get(base + "/")[0]
    ok = results["health"] == 200 and results["ready"] == 200 and results["dashboard"] == 200 and results["frontend"] == 200 and results.get("version_ok") is not False
    if require_inference:
        ok = ok and results.get("inference") == 200
    return ok, results


def rollout(namespace, timeout):
    for name in DEPLOYMENTS:
        done = kubectl("-n", namespace, "rollout", "status", f"deployment/{name}", f"--timeout={timeout}s", check=False, timeout=timeout + 60)
        if done.returncode:
            return False, f"{name}: {(done.stdout + done.stderr).strip()[-300:]}"
    return True, "rolled out"


def pod_report(namespace):
    done = kubectl("-n", namespace, "get", "pods", "-o", "json", check=False)
    pods = []
    for item in json.loads(done.stdout)["items"] if done.returncode == 0 else []:
        statuses = item["status"].get("containerStatuses", [])
        pods.append({"name": item["metadata"]["name"], "phase": item["status"]["phase"], "ready": all(s["ready"] for s in statuses) if statuses else False,
                     "restarts": sum(s["restartCount"] for s in statuses), "image": item["spec"]["containers"][0]["image"]})
    return pods


# ---------------------------------------------------------------------------------------------- flows
def deploy(env, namespace, manifest, timeout=300, gate=True, auto_rollback=True, require_inference=True, note=""):
    started, steps = time.time(), []
    record = {"action": "deploy", "env": env, "namespace": namespace, "version": manifest["version"], "images": {k: v["id"] for k, v in manifest["images"].items()},
              "image_tags": {k: v["tag"] for k, v in manifest["images"].items()}, "note": note}
    previous = current_state(namespace)
    record["previous"] = {k: {"image": v["image"], "version": v["version"]} for k, v in previous.items()}
    try:
        if gate:
            identity = release.worktree_identity()
            ok, reason = release.ci_gate(identity)
            steps.append({"step": "ci-gate", "ok": ok, "detail": reason})
            if not ok:
                raise RuntimeError("deployment blocked: " + reason)
            if manifest["version"] != identity["version"]:
                raise RuntimeError(f"deployment blocked: images are {manifest['version']} but the sources are {identity['version']} (rebuild)")
        else:
            steps.append({"step": "ci-gate", "ok": True, "detail": "SKIPPED explicitly (rehearsal)"})
        load_images(manifest)
        steps.append({"step": "load-images", "ok": True})
        folder = overlay(env, namespace, manifest)
        rendered = kubectl("kustomize", "--load-restrictor=LoadRestrictionsNone", str(folder)).stdout
        kubectl("apply", "-f", "-", stdin=rendered)
        steps.append({"step": "apply", "ok": True, "namespace": namespace})
        rolled, detail = rollout(namespace, timeout)
        steps.append({"step": "rollout", "ok": rolled, "detail": detail, "pods": pod_report(namespace)})
        if not rolled:
            raise RuntimeError("rollout failed: " + detail)
        passed, results = smoke(namespace, env, manifest["version"], require_inference)
        steps.append({"step": "smoke", "ok": passed, "results": results})
        if not passed:
            raise RuntimeError(f"post-deployment smoke tests failed: {results}")
        record["status"] = "deployed"
    except Exception as error:  # noqa: BLE001
        record["error"] = str(error)
        record["status"] = "failed"
        if auto_rollback and previous and not str(error).startswith("deployment blocked"):
            record["rollback"] = rollback(env, namespace, previous, timeout, require_inference)
            record["status"] = "rolled_back" if record["rollback"]["ok"] else "rollback_failed"
        elif str(error).startswith("deployment blocked"):
            record["status"] = "blocked"
    record["steps"] = steps
    record["seconds"] = round(time.time() - started, 1)
    release.append_history(record)
    return record


def rollback(env, namespace, previous=None, timeout=300, require_inference=True):
    previous = previous or current_state(namespace)
    out = {"ok": False, "steps": []}
    try:
        for name in DEPLOYMENTS:
            kubectl("-n", namespace, "rollout", "undo", f"deployment/{name}")
        rolled, detail = rollout(namespace, timeout)
        out["steps"].append({"step": "rollout-undo", "ok": rolled, "detail": detail})
        if not rolled:
            raise RuntimeError(detail)
        restored = current_state(namespace)
        out["restored_images"] = {k: v["image"] for k, v in restored.items()}
        expected = (previous.get("solarvision-api") or {}).get("version") or restored["solarvision-api"]["version"]
        passed, results = smoke(namespace, env, expected, require_inference)
        out["steps"].append({"step": "smoke-after-rollback", "ok": passed, "results": results})
        out["ok"] = passed and all(restored[k]["image"] == previous[k]["image"] for k in previous if k in restored)
    except Exception as error:  # noqa: BLE001
        out["error"] = str(error)
    return out


def promote(manifest_path, namespace, confirm, timeout, require_inference):
    history = release.read_history(500)
    version = release.read_json(manifest_path)["version"]
    staged = [r for r in history if r.get("env") == "staging" and r.get("action") == "deploy" and r.get("version") == version and r.get("status") == "deployed"]
    if not staged:
        raise SystemExit(f"REFUSED: version {version} has no successful, smoke-tested staging deployment")
    manifest = release.read_json(manifest_path)
    for name, item in manifest["images"].items():  # identity must not have changed since staging
        current = json.loads(run("docker", "image", "inspect", item["tag"]).stdout)[0]["Id"]
        if current != staged[-1]["images"][name]:
            raise SystemExit(f"REFUSED: image {item['tag']} changed since it was verified in staging")
    if namespace == ENV_NAMESPACE["production"] and not confirm:
        raise SystemExit("REFUSED: promoting into the real `solarvision` namespace needs --confirm-production (use --namespace solarvision-<x> to rehearse)")
    return deploy("production", namespace, manifest, timeout, gate=True, require_inference=require_inference, note=f"promoted from staging record {staged[-1]['at']}")


def simulate_failure(manifest_path, env, namespace, timeout, require_inference):
    """Deploy a deliberately broken API build (container exits at start) and prove the automatic rollback."""
    good = release.read_json(manifest_path)
    api_tag = good["images"]["api"]["tag"]
    broken_tag = f"{api_tag}-broken"
    run("docker", "build", "-t", broken_tag, "-", stdin=f'FROM {api_tag}\nCMD ["python", "-c", "raise SystemExit(3)"]\n')
    broken_id = json.loads(run("docker", "image", "inspect", broken_tag).stdout)[0]["Id"]
    broken = {**good, "version": good["version"] + "-broken", "images": {**good["images"], "api": {**good["images"]["api"], "tag": broken_tag, "id": broken_id}}}
    return deploy(env, namespace, broken, timeout, gate=False, auto_rollback=True, require_inference=require_inference, note="controlled failure rehearsal: API build exits at startup")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["deploy", "promote", "rollback", "simulate-failure", "status", "teardown"])
    parser.add_argument("--manifest", default=str(release.deploy_dir() / "images-latest.json"))
    parser.add_argument("--env", default="staging", choices=["staging", "production"])
    parser.add_argument("--to", default="production")
    parser.add_argument("--namespace")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--skip-ci-gate", action="store_true", help="rehearsal only; recorded in the history")
    parser.add_argument("--no-require-inference", action="store_true")
    parser.add_argument("--confirm-production", action="store_true")
    args = parser.parse_args()
    env = args.to if args.command == "promote" else args.env
    namespace = args.namespace or ENV_NAMESPACE[env]
    if args.command != "teardown" and namespace == ENV_NAMESPACE["production"] and args.command in ("deploy", "rollback", "simulate-failure") and not args.confirm_production:
        raise SystemExit("REFUSED: the real production namespace is only changed through `promote --confirm-production` or with --confirm-production")
    require = not args.no_require_inference
    if args.command == "deploy":
        record = deploy(env, namespace, release.read_json(args.manifest), args.timeout, gate=not args.skip_ci_gate, require_inference=require)
    elif args.command == "promote":
        record = promote(args.manifest, namespace, args.confirm_production, args.timeout, require)
    elif args.command == "rollback":
        record = release.append_history({"action": "rollback", "env": env, "namespace": namespace, **rollback(env, namespace, None, args.timeout, require)})
    elif args.command == "simulate-failure":
        record = simulate_failure(args.manifest, env, namespace, args.timeout, require)
    elif args.command == "status":
        record = {"namespace": namespace, "deployments": current_state(namespace), "pods": pod_report(namespace)}
    else:
        if namespace == ENV_NAMESPACE["production"] or not namespace.startswith("solarvision-"):
            raise SystemExit("REFUSED: teardown only removes non-production namespaces named solarvision-*")
        kubectl("delete", "namespace", namespace, "--wait=true", "--timeout=180s")
        record = {"deleted_namespace": namespace}
    print(json.dumps(record, indent=2, default=str))
    return 0 if record.get("status", "deployed") in ("deployed", "rolled_back") or "status" not in record else 1


if __name__ == "__main__":
    sys.exit(main())
