"""Record the machine, images and model digests behind a set of real-model runs (C2/C9 reproducibility).

    python -m scripts.record_environment --label laptop-final

Writes results/environment/env_<label>_<commit>.json with: git commit, Python and package versions, OS and CPU
count, the LLM_* bounds in the environment, the Docker image digests of the compose services (if docker is
available), and the Ollama server version plus the digest of every pulled model (if Ollama answers on
LLM_API_BASE or http://localhost:11434). Model digests are what make "llama3.2:3b" mean one exact set of weights.
Append-only: an existing file is refused. No host name or user name is recorded.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "results" / "environment"
IMAGES = ("ollama/ollama:latest", "grafana/otel-lgtm:latest", "python:3.12-slim")


def _run(*cmd: str) -> str:
    try:
        return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=30, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def packages() -> dict[str, str]:
    names = [re.split(r"[=<>\[ ]", line, maxsplit=1)[0] for line in (ROOT / "requirements.txt").read_text().splitlines()
             if line.strip() and not line.startswith(("#", "-"))]
    out = {}
    for n in names:
        try:
            out[n] = metadata.version(n)
        except metadata.PackageNotFoundError:
            out[n] = None
    return out


def docker_images() -> dict[str, list[str] | None]:
    if not shutil.which("docker"):
        return {}
    out = {}
    for img in IMAGES:
        raw = _run("docker", "image", "inspect", img, "--format", "{{json .RepoDigests}}")
        try:
            out[img] = json.loads(raw) if raw else None
        except ValueError:
            out[img] = None
    return out


def ollama(base: str) -> dict:
    def get(path: str):
        with urllib.request.urlopen(base.rstrip("/") + path, timeout=5) as r:  # noqa: S310 - local server
            return json.loads(r.read().decode())
    try:
        version = get("/api/version").get("version")
        tags = get("/api/tags").get("models", [])
    except (OSError, ValueError) as e:
        return {"reachable": False, "base": base, "error": type(e).__name__}
    return {"reachable": True, "base": base, "version": version,
            "models": sorted(({"name": m.get("name"), "digest": m.get("digest"), "size": m.get("size"),
                               "quantization": (m.get("details") or {}).get("quantization_level"),
                               "parameter_size": (m.get("details") or {}).get("parameter_size")} for m in tags),
                             key=lambda m: m["name"] or "")}


def collect(label: str) -> dict:
    commit = _run("git", "rev-parse", "HEAD")
    return {
        "kind": "environment",
        "label": label,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git": {"commit": commit or None, "dirty": bool(_run("git", "status", "--porcelain", "--", "agent",
                                                             "mcp_server", "common", "evaluation"))},
        "python": sys.version.split()[0],
        "os": {"system": platform.system(), "release": platform.release(), "machine": platform.machine(),
               "cpu_count": os.cpu_count()},
        "llm_env": {k: v for k, v in sorted(os.environ.items()) if k.startswith(("LLM_", "OLLAMA_", "PROMPT_VERSION"))},
        "packages": packages(),
        "docker_images": docker_images(),
        "ollama": ollama(os.getenv("LLM_API_BASE") or "http://localhost:11434"),
        "command": "python -m scripts.record_environment --label " + label,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", required=True, help="short name for this machine/run set, e.g. laptop-final")
    p.add_argument("--out-dir", type=Path, default=OUT_DIR)
    a = p.parse_args(argv)
    label = re.sub(r"[^A-Za-z0-9._-]+", "-", a.label).strip("-") or "env"
    env = collect(label)
    short = (env["git"]["commit"] or "nocommit")[:7]
    path = a.out_dir / f"env_{label}_{short}.json"
    if path.exists():
        print(f"REFUSED: {path} exists (append-only); pick another --label", file=sys.stderr)
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(env, indent=2) + "\n", encoding="utf-8")
    o = env["ollama"]
    print(f"wrote {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    print(f"ollama: {'v' + str(o.get('version')) + ', ' + str(len(o.get('models', []))) + ' models' if o['reachable'] else 'not reachable at ' + o['base']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
