"""Build, verify and (optionally) publish the SolarVision images with an exact, commit-based identity.

  python scripts/cd_build.py                      # build api + frontend, verify, write .deploy/images-<version>.json
  python scripts/cd_build.py --push --registry ghcr.io/<owner>   # ONLY with explicit flag AND an existing `docker login`

Version = git commit (+ `-wip<hash>` when the working tree has uncommitted changes). Images contain public sources
only (see .dockerignore): the build refuses to finish if a checkpoint, database, dataset or secret file is found in /app.
Model weights are distributed separately (DVC / registry mode mounts); they are never baked into an image.
"""

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.mlops import release  # noqa: E402

FORBIDDEN = ["*.pth", "*.pt", "*.onnx", "*.sqlite3", "*.db", "mlflow.db", ".env", "config.local", "*.pem", "*.key", "id_rsa*"]
IMAGES = {"api": (ROOT, "Dockerfile"), "frontend": (ROOT / "frontend", "frontend/Dockerfile")}


def docker(*args, check=True, timeout=3600):
    done = subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if check and done.returncode:
        raise RuntimeError(f"docker {' '.join(args[:3])} failed: {(done.stderr or done.stdout)[-800:]}")
    return done


def scan_contents(tag):
    """No private artefact may be inside the image application directory."""
    expression = " -o ".join(f"-name '{pattern}'" for pattern in FORBIDDEN)
    done = docker("run", "--rm", "--pull=never", "--entrypoint", "sh", tag, "-c", f"find /app -xdev -not -path '*/node_modules/*' \\( {expression} \\) 2>/dev/null | head -20")
    return [line for line in done.stdout.splitlines() if line.strip()]


def verify_api_identity(tag, version):
    """Run the image and read GET /version: the running code reports the exact version that was built."""
    name = f"sv-verify-{int(time.time())}"
    docker("run", "-d", "--pull=never", "--name", name, "-p", "127.0.0.1::8000", "-e", "YOLO_OFFLINE=true", "-e", "HF_HUB_OFFLINE=1", tag)
    try:
        port = docker("port", name, "8000/tcp").stdout.strip().splitlines()[0].rsplit(":", 1)[1]
        deadline = time.time() + 120
        while time.time() < deadline:
            try:
                data = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/version", timeout=5))
                return data
            except OSError:
                time.sleep(1)
        raise RuntimeError("API image did not answer /version in 120 s: " + docker("logs", name, check=False).stdout[-400:])
    finally:
        docker("rm", "-f", name, check=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--version")
    parser.add_argument("--push", action="store_true")
    parser.add_argument("--registry", default="")
    parser.add_argument("--only", default="api,frontend")
    args = parser.parse_args()
    identity = release.worktree_identity()
    version = args.version or identity["version"]
    manifest = {"version": version, "git_sha": identity["git_sha"], "dirty": identity["dirty"], "worktree_hash": identity["worktree_hash"],
                "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "images": {}, "pushed": False}
    for name in [n for n in args.only.split(",") if n]:
        context, dockerfile = IMAGES[name]
        tag = f"solarvision-{name}:{version}"
        docker("build", "--pull=false", "--build-arg", f"APP_VERSION={version}", "--build-arg", f"GIT_SHA={identity['git_sha']}", "-t", tag, "-f", str(ROOT / dockerfile), str(context))
        inspect = json.loads(docker("image", "inspect", tag).stdout)[0]
        found = scan_contents(tag)
        if found:
            raise SystemExit(f"REFUSED: private/binary artefacts inside {tag}: {found}")
        labels = inspect["Config"].get("Labels") or {}
        if labels.get("org.opencontainers.image.version") != version:
            raise SystemExit(f"label mismatch on {tag}: {labels}")
        manifest["images"][name] = {"tag": tag, "id": inspect["Id"], "size_mb": round(inspect["Size"] / 1e6), "labels": {k: v for k, v in labels.items() if k.startswith("org.opencontainers")}}
        print(f"built {tag} {inspect['Id'][:19]} clean of private artefacts")
    if "api" in manifest["images"]:
        served = verify_api_identity(manifest["images"]["api"]["tag"], version)
        if served["app_version"] != version or served["git_sha"] != identity["git_sha"]:
            raise SystemExit(f"image reports {served}, expected {version}")
        manifest["images"]["api"]["served_identity"] = {k: served[k] for k in ("app_version", "git_sha", "model_source")}
        print("api image serves identity", manifest["images"]["api"]["served_identity"])
    if args.push:
        if not args.registry:
            raise SystemExit("--push needs --registry")
        for name, item in manifest["images"].items():
            remote = f"{args.registry}/solarvision-{name}:{version}"
            docker("tag", item["tag"], remote)
            out = docker("push", remote).stdout
            digest = next((word for word in out.split() if word.startswith("sha256:")), None)
            item["remote"] = {"ref": remote, "digest": digest}
        manifest["pushed"] = True
    release.write_json(release.deploy_dir() / f"images-{version}.json", manifest)
    release.write_json(release.deploy_dir() / "images-latest.json", manifest)
    print(json.dumps({k: v for k, v in manifest.items() if k != "images"}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
