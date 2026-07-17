from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .errors import ErrorCode, MediaPullerError
from .models import Platform


TELEGRAM_HOSTS = {"t.me", "www.t.me", "telegram.me", "www.telegram.me"}
INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com"}
REDDIT_HOSTS = {
    "reddit.com",
    "www.reddit.com",
    "old.reddit.com",
    "redd.it",
    "www.redd.it",
}


def canonicalize_url(value: str) -> str:
    parsed = urlsplit(value.strip())
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT,
            "Target must be an absolute http(s) URL.",
        )
    path = parsed.path or "/"
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), path, "", ""))


def redact_url(value: str) -> str:
    try:
        return canonicalize_url(value)
    except MediaPullerError:
        return "<invalid-url>"


def detect_platform(value: str) -> Platform:
    parsed = urlsplit(canonicalize_url(value))
    host = parsed.netloc.lower()
    if host in TELEGRAM_HOSTS:
        return Platform.TELEGRAM
    if host in INSTAGRAM_HOSTS:
        return Platform.INSTAGRAM
    if host in REDDIT_HOSTS or host.endswith(".reddit.com"):
        return Platform.REDDIT
    return Platform.UNKNOWN


def instagram_profile(value: str) -> str:
    parsed = urlsplit(canonicalize_url(value))
    parts = [part for part in parsed.path.split("/") if part]
    if not parts or parts[0] in {"p", "reel", "stories", "explore"}:
        raise MediaPullerError(
            ErrorCode.UNSUPPORTED_TARGET,
            "Instagram MVP accepts profile URLs.",
        )
    return parts[0]


def telegram_target(value: str) -> tuple[str, bool]:
    parsed = urlsplit(canonicalize_url(value))
    parts = [part for part in parsed.path.split("/") if part]
    if not parts:
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT, "Telegram URL has no chat name."
        )
    if parts[0] in {"joinchat", "+"} or parts[0].startswith("+"):
        raise MediaPullerError(
            ErrorCode.UNSUPPORTED_TARGET,
            "Invite links require an already authorized and joined account.",
        )
    is_message = (parts[0] == "c" and len(parts) >= 3) or (
        len(parts) >= 2 and parts[-1].isdigit()
    )
    return parts[0], is_message


def safe_output_path(root: Path, filename: str) -> Path:
    clean_name = filename.strip()
    if "/" in clean_name or "\\" in clean_name or Path(clean_name).name != clean_name:
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT,
            "Manifest filename must not contain directories.",
        )
    if not clean_name or clean_name in {".", ".."}:
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT, "Manifest filename is invalid."
        )
    root_resolved = root.expanduser().resolve()
    candidate = (root_resolved / clean_name).resolve()
    if candidate.parent != root_resolved:
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT, "Manifest filename escapes output directory."
        )
    return candidate
