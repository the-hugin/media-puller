from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import ErrorCode, MediaPullerError


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_state_dir() -> Path:
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "media-puller"
    return Path.home() / ".local" / "state" / "media-puller"


def default_config_path() -> Path:
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "media-puller" / "config.json"
    return Path.home() / ".config" / "media-puller" / "config.json"


@dataclass(slots=True)
class AppConfig:
    state_dir: Path
    tools: dict[str, str] = field(default_factory=dict)
    expected_versions: dict[str, str] = field(default_factory=dict)
    expected_sha256: dict[str, str] = field(default_factory=dict)
    tdl_namespace: str = "default"
    source_path: Path | None = None

    @property
    def tdl_storage_dir(self) -> Path:
        return self.state_dir / "auth" / "tdl" / "data"

    @property
    def tdl_storage_arg(self) -> str:
        return f"type=bolt,path={self.tdl_storage_dir}"


def _read_json(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT, f"Config file not found: {path}"
        ) from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT, f"Invalid config file: {path}"
        ) from exc
    if not isinstance(raw, dict):
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT, "Config root must be a JSON object."
        )
    return raw


def load_config(
    config_path: Path | None = None, state_dir: Path | None = None
) -> AppConfig:
    selected = config_path
    if selected is None and os.environ.get("MEDIA_PULLER_CONFIG"):
        selected = Path(os.environ["MEDIA_PULLER_CONFIG"])
    if selected is None:
        global_config = default_config_path()
        if global_config.exists():
            selected = global_config
    if selected is None:
        local = project_root() / ".media-puller.local.json"
        if local.exists():
            selected = local

    data: dict[str, Any] = (
        _read_json(selected.expanduser().resolve()) if selected else {}
    )
    configured_state = data.get("state_dir")
    resolved_state = state_dir or (
        Path(configured_state) if configured_state else default_state_dir()
    )
    tools = data.get("tools") or {}
    expected = data.get("expected_versions") or {}
    expected_sha256 = data.get("expected_sha256") or {}
    if not all(
        isinstance(value, dict) for value in (tools, expected, expected_sha256)
    ):
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT,
            "Config tools, expected_versions, and expected_sha256 must be objects.",
        )

    config = AppConfig(
        state_dir=resolved_state.expanduser().resolve(),
        tools={str(key): str(value) for key, value in tools.items()},
        expected_versions={str(key): str(value) for key, value in expected.items()},
        expected_sha256={
            str(key): str(value).lower() for key, value in expected_sha256.items()
        },
        tdl_namespace=str(data.get("tdl_namespace") or "default"),
        source_path=selected.expanduser().resolve() if selected else None,
    )
    return config
