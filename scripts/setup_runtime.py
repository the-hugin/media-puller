from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import venv
from pathlib import Path
from typing import Any


PINNED_VERSIONS = {
    "instaloader": "4.15.2",
    "gallery-dl": "1.32.6",
    "yt-dlp": "2026.7.4",
}
EXPECTED_TOOL_VERSIONS = {**PINNED_VERSIONS, "yt-dlp": "2026.07.04"}
SENSITIVE_ENV_MARKERS = ("TOKEN", "SECRET", "PASSWORD", "PASSCODE", "COOKIE")


def default_state_dir() -> Path:
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "media-puller"
    return Path.home() / ".local" / "state" / "media-puller"


def default_config_path() -> Path:
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "media-puller" / "config.json"
    return Path.home() / ".config" / "media-puller" / "config.json"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def probe_tdl_version(path: Path) -> str:
    environment = {
        key: value
        for key, value in os.environ.items()
        if not any(marker in key.upper() for marker in SENSITIVE_ENV_MARKERS)
    }
    completed = subprocess.run(
        [str(path), "version"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=8,
        check=False,
        shell=False,
        env=environment,
    )
    match = re.search(r"Version:\s*([^\s]+)", completed.stdout, re.IGNORECASE)
    if completed.returncode != 0 or match is None:
        raise RuntimeError("tdl version probe failed")
    return match.group(1)


def atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Config root must be an object: {path}")
    return payload


def executable_path(venv_dir: Path, name: str) -> Path:
    scripts = venv_dir / ("Scripts" if os.name == "nt" else "bin")
    suffix = ".exe" if os.name == "nt" else ""
    return scripts / f"{name}{suffix}"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Install pinned media-puller Python backends into an isolated venv."
    )
    parser.add_argument("--state-dir", type=Path, default=default_state_dir())
    parser.add_argument("--config", type=Path, default=default_config_path())
    parser.add_argument("--tdl-path", type=Path)
    parser.add_argument("--tdl-version", default="0.20.3")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    repo_root = Path(__file__).resolve().parents[1]
    requirements = repo_root / "runtime-requirements.txt"
    state_dir = args.state_dir.expanduser().resolve()
    config_path = args.config.expanduser().resolve()
    venv_dir = state_dir / "runtime" / "python"
    tdl_path = args.tdl_path.expanduser().resolve() if args.tdl_path else None
    tdl_sha256 = None
    if tdl_path:
        if not tdl_path.is_file():
            raise FileNotFoundError(tdl_path)
        tdl_sha256 = sha256_file(tdl_path)
        actual_tdl_version = probe_tdl_version(tdl_path)
        if actual_tdl_version != args.tdl_version:
            raise RuntimeError(
                f"tdl version mismatch: expected {args.tdl_version}, "
                f"found {actual_tdl_version}"
            )

    if not executable_path(venv_dir, "python").exists():
        venv.EnvBuilder(with_pip=True, clear=False).create(venv_dir)
    runtime_python = executable_path(venv_dir, "python")
    subprocess.run(
        [
            str(runtime_python),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--requirement",
            str(requirements),
        ],
        check=True,
        shell=False,
    )

    tools = {
        name: str(executable_path(venv_dir, name)) for name in PINNED_VERSIONS
    }
    missing_tools = [name for name, path in tools.items() if not Path(path).is_file()]
    if missing_tools:
        raise RuntimeError(f"Pinned tool entry points are missing: {missing_tools}")
    expected_versions = dict(EXPECTED_TOOL_VERSIONS)
    expected_sha256: dict[str, str] = {}
    if tdl_path and tdl_sha256:
        tools["tdl"] = str(tdl_path)
        expected_versions["tdl"] = args.tdl_version
        expected_sha256["tdl"] = tdl_sha256

    config = load_json(config_path)
    for key in ("tools", "expected_versions", "expected_sha256"):
        if key in config and not isinstance(config[key], dict):
            raise ValueError(f"Config {key} must be an object: {config_path}")
    config["state_dir"] = str(state_dir)
    config["tools"] = {**config.get("tools", {}), **tools}
    config["expected_versions"] = {
        **config.get("expected_versions", {}),
        **expected_versions,
    }
    config["expected_sha256"] = {
        **config.get("expected_sha256", {}),
        **expected_sha256,
    }
    config.setdefault("tdl_namespace", "default")
    atomic_json(config_path, config)

    manifest = {
        "schema_version": 1,
        "python": sys.version.split()[0],
        "venv": str(venv_dir),
        "requirements": str(requirements),
        "requirements_sha256": sha256_file(requirements),
        "tools": tools,
        "versions": expected_versions,
        "packages": PINNED_VERSIONS,
    }
    manifest_path = state_dir / "runtime" / "runtime-manifest.json"
    atomic_json(manifest_path, manifest)
    print(
        json.dumps(
            {
                "ok": True,
                "config": str(config_path),
                "runtime_manifest": str(manifest_path),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
