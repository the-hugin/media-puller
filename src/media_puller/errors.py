from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    UNSUPPORTED_TARGET = "UNSUPPORTED_TARGET"
    BACKEND_UNAVAILABLE = "BACKEND_UNAVAILABLE"
    BACKEND_BUSY = "BACKEND_BUSY"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    BLOCKED_403 = "BLOCKED_403"
    RATE_LIMITED = "RATE_LIMITED"
    TIMEOUT = "TIMEOUT"
    DOWNLOAD_FAILED = "DOWNLOAD_FAILED"
    PARTIAL = "PARTIAL"
    VERIFY_FAILED = "VERIFY_FAILED"
    JOB_NOT_FOUND = "JOB_NOT_FOUND"
    INTERNAL_ERROR = "INTERNAL_ERROR"


EXIT_CODES: dict[ErrorCode, int] = {
    ErrorCode.INVALID_ARGUMENT: 2,
    ErrorCode.UNSUPPORTED_TARGET: 2,
    ErrorCode.BACKEND_UNAVAILABLE: 3,
    ErrorCode.AUTH_REQUIRED: 4,
    ErrorCode.BLOCKED_403: 5,
    ErrorCode.RATE_LIMITED: 6,
    ErrorCode.PARTIAL: 7,
    ErrorCode.VERIFY_FAILED: 8,
    ErrorCode.BACKEND_BUSY: 9,
    ErrorCode.TIMEOUT: 10,
    ErrorCode.DOWNLOAD_FAILED: 11,
    ErrorCode.JOB_NOT_FOUND: 12,
    ErrorCode.INTERNAL_ERROR: 1,
}


@dataclass(slots=True)
class MediaPullerError(Exception):
    code: ErrorCode
    message: str
    detail: dict[str, Any] | None = None
    retryable: bool = False

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.code]

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "code": self.code.value,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.detail:
            result["detail"] = self.detail
        return result

    def __str__(self) -> str:
        return f"{self.code.value}: {self.message}"
