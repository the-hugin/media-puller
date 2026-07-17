from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Iterable

from .errors import ErrorCode, MediaPullerError
from .models import CommandResult, CommandSpec


SENSITIVE_FLAGS = {
    "--password",
    "--passcode",
    "--proxy",
    "--cookie",
    "--cookies",
    "--header",
    "--authorization",
    "--login",
    "--sessionfile",
}

SENSITIVE_ENV_MARKERS = (
    "TOKEN",
    "API_KEY",
    "PASSWORD",
    "PASSCODE",
    "COOKIE",
    "AUTHORIZATION",
    "CREDENTIAL",
)


def sanitized_environment() -> dict[str, str]:
    return {
        key: value
        for key, value in os.environ.items()
        if not any(marker in key.upper() for marker in SENSITIVE_ENV_MARKERS)
    }


def redact_command(args: Iterable[str]) -> list[str]:
    values = list(args)
    redacted: list[str] = []
    hide_next = False
    for value in values:
        if hide_next:
            redacted.append("<redacted>")
            hide_next = False
            continue
        lowered = value.lower()
        if lowered in SENSITIVE_FLAGS:
            redacted.append(value)
            hide_next = True
            continue
        if lowered.startswith("http://") or lowered.startswith("https://"):
            from .urls import redact_url

            redacted.append(redact_url(value))
            continue
        redacted.append(value)
    return redacted


def _tail(path: Path, start_offset: int, max_bytes: int = 65_536) -> str:
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            end = handle.tell()
            start = max(start_offset, end - max_bytes)
            handle.seek(start)
            return handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _tree_size(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for candidate in path.rglob("*"):
        if candidate.is_file():
            try:
                total += candidate.stat().st_size
            except OSError:
                continue
    return total


class CommandRunner:
    def run(self, spec: CommandSpec, log_path: Path) -> CommandResult:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        with log_path.open("ab") as log:
            start_offset = log.tell()
            rendered = " ".join(redact_command(spec.args))
            log.write(
                f"\n[{spec.stage}] {rendered}\n".encode("utf-8", errors="replace")
            )
            log.flush()
            try:
                process = subprocess.Popen(
                    spec.args,
                    cwd=str(spec.cwd) if spec.cwd else None,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    shell=False,
                    env=sanitized_environment(),
                )
            except OSError as exc:
                raise MediaPullerError(
                    ErrorCode.BACKEND_UNAVAILABLE,
                    f"Failed to start backend stage {spec.stage}.",
                    {"exception": type(exc).__name__},
                ) from exc

            timed_out = False
            budget_exceeded = False
            deadline = time.monotonic() + spec.timeout_seconds
            baseline_bytes = _tree_size(spec.budget_path) if spec.budget_path else 0
            next_budget_check = time.monotonic()
            while True:
                polled = process.poll()
                if polled is not None:
                    returncode = polled
                    break
                now = time.monotonic()
                if now >= deadline:
                    timed_out = True
                    break
                if (
                    spec.budget_path is not None
                    and spec.max_new_bytes is not None
                    and now >= next_budget_check
                ):
                    current_bytes = _tree_size(spec.budget_path)
                    if current_bytes - baseline_bytes > spec.max_new_bytes:
                        budget_exceeded = True
                        break
                    next_budget_check = now + 2.0
                time.sleep(0.25)

            if timed_out or budget_exceeded:
                process.terminate()
                try:
                    returncode = process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    returncode = process.wait(timeout=10)

        return CommandResult(
            stage=spec.stage,
            returncode=returncode,
            duration_seconds=round(time.monotonic() - started, 3),
            timed_out=timed_out,
            budget_exceeded=budget_exceeded,
            log_path=log_path,
            tail=_tail(log_path, start_offset),
        )

    def run_interactive(self, args: list[str], cwd: Path | None = None) -> int:
        try:
            completed = subprocess.run(
                args,
                cwd=str(cwd) if cwd else None,
                shell=False,
                check=False,
                env=sanitized_environment(),
            )
        except OSError as exc:
            raise MediaPullerError(
                ErrorCode.BACKEND_UNAVAILABLE,
                "Failed to start interactive backend.",
                {"exception": type(exc).__name__},
            ) from exc
        return completed.returncode
