from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any


class Platform(StrEnum):
    TELEGRAM = "telegram"
    INSTAGRAM = "instagram"
    REDDIT = "reddit"
    MANIFEST = "manifest"
    UNKNOWN = "unknown"


class JobStatus(StrEnum):
    PLANNED = "planned"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(slots=True)
class ToolInfo:
    name: str
    available: bool
    path: str | None = None
    version: str | None = None
    expected_version: str | None = None
    version_match: bool | None = None
    sha256: str | None = None
    expected_sha256: str | None = None
    hash_match: bool | None = None
    warning: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value is not None}


@dataclass(slots=True)
class ProbeResult:
    target: str
    platform: Platform
    backend: str | None
    ready: bool
    auth: str
    capabilities: list[str] = field(default_factory=list)
    missing_tools: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    next_action: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["platform"] = self.platform.value
        return {
            key: value for key, value in data.items() if value not in (None, [], {})
        }


@dataclass(slots=True)
class PullRequest:
    target: str
    output_dir: Path
    backend: str = "auto"
    timeout_seconds: int = 21_600
    max_items: int | None = None
    max_bytes: int | None = None
    concurrency: int = 4
    media_types: tuple[str, ...] = ("image", "video")
    include_profile_pic: bool = True
    include_ephemeral: bool = False
    login: str | None = None
    sessionfile: Path | None = None
    verify: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "output_dir": str(self.output_dir),
            "backend": self.backend,
            "timeout_seconds": self.timeout_seconds,
            "max_items": self.max_items,
            "max_bytes": self.max_bytes,
            "concurrency": self.concurrency,
            "media_types": list(self.media_types),
            "include_profile_pic": self.include_profile_pic,
            "include_ephemeral": self.include_ephemeral,
            "login": self.login,
            "sessionfile": str(self.sessionfile) if self.sessionfile else None,
            "verify": self.verify,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PullRequest":
        return cls(
            target=str(data["target"]),
            output_dir=Path(data["output_dir"]),
            backend=str(data.get("backend", "auto")),
            timeout_seconds=int(data.get("timeout_seconds", 21_600)),
            max_items=data.get("max_items"),
            max_bytes=data.get("max_bytes"),
            concurrency=int(data.get("concurrency", 4)),
            media_types=tuple(data.get("media_types", ["image", "video"])),
            include_profile_pic=bool(data.get("include_profile_pic", True)),
            include_ephemeral=bool(data.get("include_ephemeral", False)),
            login=data.get("login"),
            sessionfile=Path(data["sessionfile"]) if data.get("sessionfile") else None,
            verify=bool(data.get("verify", True)),
        )


@dataclass(slots=True)
class CommandSpec:
    stage: str
    args: list[str]
    timeout_seconds: int
    cwd: Path | None = None
    budget_path: Path | None = None
    max_new_bytes: int | None = None


@dataclass(slots=True)
class CommandResult:
    stage: str
    returncode: int
    duration_seconds: float
    timed_out: bool
    budget_exceeded: bool
    log_path: Path
    tail: str


@dataclass(slots=True)
class JobRecord:
    id: str
    created_at: str
    updated_at: str
    platform: str
    backend: str
    target: str
    output_dir: str
    status: str
    options: dict[str, Any]
    log_path: str
    error_code: str | None = None
    message: str | None = None
    exit_code: int | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        options = dict(data["options"])
        login = options.pop("login", None)
        sessionfile = options.pop("sessionfile", None)
        if login is not None:
            options["login_configured"] = True
        if sessionfile is not None:
            options["sessionfile_configured"] = True
        data["options"] = options
        return {key: value for key, value in data.items() if value is not None}
