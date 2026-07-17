from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from ..config import AppConfig
from ..errors import ErrorCode, MediaPullerError
from ..models import CommandResult, CommandSpec, Platform, ProbeResult, PullRequest
from ..tools import ToolRegistry


@dataclass(slots=True)
class AdapterContext:
    config: AppConfig
    tools: ToolRegistry
    job_id: str
    job_dir: Path
    resume: bool = False
    dry_run: bool = False


def classify_backend_failure(result: CommandResult, backend: str) -> MediaPullerError:
    if result.budget_exceeded:
        return MediaPullerError(
            ErrorCode.PARTIAL,
            f"Backend {backend} exceeded the transfer byte budget.",
            {"stage": result.stage, "log": str(result.log_path)},
        )
    if result.timed_out:
        return MediaPullerError(
            ErrorCode.TIMEOUT,
            f"Backend {backend} timed out during {result.stage}.",
            {"stage": result.stage, "log": str(result.log_path)},
            retryable=True,
        )
    text = result.tail.lower()
    detail = {
        "stage": result.stage,
        "exit_code": result.returncode,
        "log": str(result.log_path),
    }
    if "not authorized" in text or "please login" in text or "login required" in text:
        return MediaPullerError(
            ErrorCode.AUTH_REQUIRED,
            f"Backend {backend} requires a user-managed session.",
            detail,
        )
    if (
        "403" in text
        or "forbidden" in text
        or "blocked for url" in text
        or "blocked by network security" in text
    ):
        return MediaPullerError(
            ErrorCode.BLOCKED_403,
            f"Backend {backend} was blocked by the source.",
            detail,
        )
    if (
        "429" in text
        or "too many requests" in text
        or "flood wait" in text
        or "rate limit" in text
    ):
        return MediaPullerError(
            ErrorCode.RATE_LIMITED,
            f"Backend {backend} was rate limited.",
            detail,
            retryable=True,
        )
    return MediaPullerError(
        ErrorCode.DOWNLOAD_FAILED,
        f"Backend {backend} failed during {result.stage}.",
        detail,
        retryable=True,
    )


class Adapter(ABC):
    platform: Platform
    backend: str
    tool_name: str

    @abstractmethod
    def probe(self, target: str, tools: ToolRegistry) -> ProbeResult:
        raise NotImplementedError

    @abstractmethod
    def plan(self, request: PullRequest, context: AdapterContext) -> list[CommandSpec]:
        raise NotImplementedError

    def lock_name(self, context: AdapterContext) -> str:
        return self.backend

    def validate_success(self, result: CommandResult) -> MediaPullerError | None:
        if result.returncode != 0 or result.timed_out or result.budget_exceeded:
            return classify_backend_failure(result, self.backend)
        lowered = result.tail.lower()
        false_success_markers = (
            "failed to process",
            "fatal error",
            "403 client error: blocked",
        )
        if any(marker in lowered for marker in false_success_markers):
            return classify_backend_failure(result, self.backend)
        return None
