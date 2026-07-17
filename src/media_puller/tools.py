from __future__ import annotations

import os
import re
import shutil
import subprocess
import hashlib
from dataclasses import dataclass
from pathlib import Path

from .config import AppConfig
from .errors import ErrorCode, MediaPullerError
from .models import ToolInfo
from .runner import sanitized_environment


@dataclass(frozen=True, slots=True)
class ToolSpec:
    command: str
    version_args: tuple[str, ...]
    version_pattern: str | None = None


TOOL_SPECS: dict[str, ToolSpec] = {
    "tdl": ToolSpec("tdl", ("version",), r"Version:\s*([^\s]+)"),
    "instaloader": ToolSpec(
        "instaloader", ("--version",), r"(?m)^([0-9]+(?:\.[0-9]+)+)\s*$"
    ),
    "gallery-dl": ToolSpec("gallery-dl", ("--version",), r"([0-9]+(?:\.[0-9]+)+)"),
    "yt-dlp": ToolSpec("yt-dlp", ("--version",), r"([^\s]+)"),
    "aria2c": ToolSpec("aria2c", ("--version",), r"aria2 version\s+([^\s]+)"),
    "ffmpeg": ToolSpec("ffmpeg", ("-version",), r"ffmpeg version\s+([^\s]+)"),
    "ffprobe": ToolSpec("ffprobe", ("-version",), r"ffprobe version\s+([^\s]+)"),
    "streamlink": ToolSpec("streamlink", ("--version",), r"([0-9]+(?:\.[0-9]+)+)"),
}


ENV_NAMES = {
    name: "MEDIA_PULLER_" + name.upper().replace("-", "_") for name in TOOL_SPECS
}


class ToolRegistry:
    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def resolve(self, name: str) -> Path | None:
        spec = TOOL_SPECS[name]
        configured = self.config.tools.get(name) or os.environ.get(ENV_NAMES[name])
        if configured:
            path = Path(configured).expanduser()
            if path.is_file():
                return path.resolve()
            discovered = shutil.which(configured)
            return Path(discovered).resolve() if discovered else None
        discovered = shutil.which(spec.command)
        return Path(discovered).resolve() if discovered else None

    def require(self, name: str) -> Path:
        path = self.resolve(name)
        if path is None:
            raise FileNotFoundError(name)
        info = self.inspect(name)
        if info.expected_sha256 and info.hash_match is not True:
            raise MediaPullerError(
                ErrorCode.BACKEND_UNAVAILABLE,
                f"Configured {name} failed SHA256 verification.",
                {"tool": name, "path": str(path)},
            )
        if info.expected_version and info.version_match is not True:
            raise MediaPullerError(
                ErrorCode.BACKEND_UNAVAILABLE,
                f"Configured {name} failed version verification.",
                {
                    "tool": name,
                    "expected_version": info.expected_version,
                    "actual_version": info.version,
                },
            )
        return path

    def resolve_trusted(self, name: str) -> Path | None:
        path = self.resolve(name)
        if path is None:
            return None
        if name in self.config.expected_versions or name in self.config.expected_sha256:
            return self.require(name)
        return path

    def _sha256(self, path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
        return digest.hexdigest()

    def inspect(self, name: str) -> ToolInfo:
        spec = TOOL_SPECS[name]
        path = self.resolve(name)
        expected = self.config.expected_versions.get(name)
        expected_hash = self.config.expected_sha256.get(name)
        if path is None:
            return ToolInfo(
                name=name,
                available=False,
                expected_version=expected,
                expected_sha256=expected_hash,
            )
        actual_hash = None
        hash_warning = None
        if expected_hash:
            try:
                actual_hash = self._sha256(path)
            except OSError as exc:
                hash_warning = f"SHA256 probe failed: {type(exc).__name__}"
        hash_match = (
            None
            if expected_hash is None or actual_hash is None
            else actual_hash == expected_hash
        )
        try:
            completed = subprocess.run(
                [str(path), *spec.version_args],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
                check=False,
                env=sanitized_environment(),
            )
            output = completed.stdout.strip()
            version = None
            if spec.version_pattern:
                match = re.search(spec.version_pattern, output, re.IGNORECASE)
                version = match.group(1) if match else None
            warnings: list[str] = [hash_warning] if hash_warning else []
            if completed.returncode != 0:
                warnings.append(f"version command exited with {completed.returncode}")
            if "RequestsDependencyWarning" in output:
                warnings.append("Python requests dependency warning detected")
            version_match = (
                None if expected is None or version is None else version == expected
            )
            if expected and version_match is False:
                warnings.append(f"expected {expected}, found {version}")
            if expected_hash and hash_match is False:
                warnings.append("SHA256 mismatch")
            return ToolInfo(
                name=name,
                available=True,
                path=str(path),
                version=version,
                expected_version=expected,
                version_match=version_match,
                sha256=actual_hash,
                expected_sha256=expected_hash,
                hash_match=hash_match,
                warning="; ".join(warnings) if warnings else None,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return ToolInfo(
                name=name,
                available=True,
                path=str(path),
                expected_version=expected,
                sha256=actual_hash,
                expected_sha256=expected_hash,
                hash_match=hash_match,
                warning="; ".join(
                    filter(
                        None,
                        (
                            hash_warning,
                            f"version probe failed: {type(exc).__name__}",
                            "SHA256 mismatch" if hash_match is False else None,
                        ),
                    )
                ),
            )

    def inspect_all(self) -> list[ToolInfo]:
        return [self.inspect(name) for name in TOOL_SPECS]
