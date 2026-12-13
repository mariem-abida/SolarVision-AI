"""Static validation of the Kubernetes manifests and compose file (no cluster, no network).

Renders every overlay with `kubectl kustomize` and checks the properties the deployment strategy relies on:
namespace consistency, readiness/liveness probes, resource requests, pinned (non-`latest`) images, read-only model
mounts, no plaintext secrets, no privileged containers. Also validates kubernetes/solarvision-prefect.yaml and `docker compose config`.
"""

import os
import re
import shutil
import secrets
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SECRET_NAME = re.compile(r"(PASSWORD|TOKEN|SECRET|API_?KEY|CREDENTIAL)", re.I)


def render(path):
    done = subprocess.run(["kubectl", "kustomize", "--load-restrictor=LoadRestrictionsNone", str(path)], capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise SystemExit(f"kustomize failed for {path}: {done.stderr[-400:]}")
    return [d for d in yaml.safe_load_all(done.stdout) if d]


def check_documents(label, docs, namespace=None):
    problems = []
    kinds = {d["kind"] for d in docs}
    if namespace:
        names = [d["metadata"]["name"] for d in docs if d["kind"] == "Namespace"]
        if names != [namespace]:
            problems.append(f"{label}: Namespace objects {names}, expected [{namespace}]")
        for d in docs:
            if d["kind"] != "Namespace" and d["metadata"].get("namespace") != namespace:
                problems.append(f"{label}: {d['kind']}/{d['metadata']['name']} not in namespace {namespace}")
    for d in docs:
        if d["kind"] not in ("Deployment", "StatefulSet"):
            continue
        pod = d["spec"]["template"]["spec"]
        for c in pod["containers"]:
            where = f"{label}: {d['kind']}/{d['metadata']['name']}/{c['name']}"
            image = c["image"]
            if ":" not in image.rsplit("/", 1)[-1] or image.endswith(":latest"):
                problems.append(f"{where}: image {image} must have an explicit non-latest tag")
            for probe in ("readinessProbe", "livenessProbe"):
                if probe not in c:
                    problems.append(f"{where}: missing {probe}")
            if not c.get("resources", {}).get("requests"):
                problems.append(f"{where}: missing resource requests")
            if (c.get("securityContext") or {}).get("privileged"):
                problems.append(f"{where}: privileged container")
            for env in c.get("env", []):
                if SECRET_NAME.search(env["name"]) and "value" in env and env["value"]:
                    problems.append(f"{where}: plaintext secret-like variable {env['name']}")
            for mount in c.get("volumeMounts", []):
                if mount["name"] in ("models", "runs") and not mount.get("readOnly"):
                    problems.append(f"{where}: model volume {mount['name']} must be mounted read-only")
    return problems, kinds


def main():
    if not shutil.which("kubectl"):
        raise SystemExit("kubectl is required to render kustomize overlays")
    problems = []
    for env, namespace in (("staging", "solarvision-staging"), ("production", "solarvision")):
        docs = render(ROOT / "kubernetes" / "overlays" / env)
        found, kinds = check_documents(env, docs, namespace)
        problems += found
        for needed in ("Deployment", "Service", "PersistentVolumeClaim", "Namespace"):
            if needed not in kinds:
                problems.append(f"{env}: no {needed} rendered")
        print(f"{env}: {len(docs)} objects rendered, namespace {namespace}")
    monitoring = render(ROOT / "kubernetes" / "monitoring")
    found, kinds = check_documents("monitoring", monitoring, "solarvision-monitoring")
    problems += found
    for service in ("prometheus", "alertmanager", "grafana", "alert-sink"):
        if not any(d["kind"] == "Service" and d["metadata"]["name"] == service and d["spec"]["type"] == "ClusterIP" for d in monitoring):
            problems.append(f"monitoring: Service {service} missing or exposed beyond the cluster")
    print(f"monitoring: {len(monitoring)} objects rendered, namespace solarvision-monitoring")
    platform = render(ROOT / "kubernetes" / "platform")
    # The Namespace object itself belongs to the staging overlay; every platform object must still land in it.
    found, kinds = check_documents("platform", platform)
    problems += found
    problems += [f"platform: {d['kind']}/{d['metadata']['name']} not in namespace solarvision-staging" for d in platform if d["metadata"].get("namespace") != "solarvision-staging"]
    for service in ("prefect-server", "mlflow", "pipeline-exporter", "solarvision-api-registry"):
        if not any(d["kind"] == "Service" and d["metadata"]["name"] == service and d["spec"]["type"] == "ClusterIP" for d in platform):
            problems.append(f"platform: Service {service} missing or exposed beyond the cluster")
    print(f"platform: {len(platform)} objects rendered, namespace solarvision-staging")
    prefect = list(yaml.safe_load_all((ROOT / "kubernetes" / "solarvision-prefect.yaml").read_text(encoding="utf-8")))
    problems += check_documents("prefect", [d for d in prefect if d])[0]
    done = subprocess.run(["docker", "compose", "config", "--quiet"], cwd=ROOT, capture_output=True, text=True)
    if done.returncode and shutil.which("docker"):
        problems.append("docker compose config failed: " + done.stderr[-200:])
    if shutil.which("docker"):
        env = {**os.environ, "GRAFANA_ADMIN_PASSWORD": secrets.token_hex(8)}
        done = subprocess.run(["docker", "compose", "-f", "compose.monitoring.yaml", "config", "--quiet"], cwd=ROOT, capture_output=True, text=True, env=env)
        if done.returncode:
            problems.append("docker compose config (monitoring) failed: " + done.stderr[-200:])
    for problem in problems:
        print("PROBLEM:", problem)
    print("manifests OK" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
