from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .errors import ErrorCode, MediaPullerError
from .runner import sanitized_environment
from .urls import canonicalize_url, safe_output_path
from .verify import MEDIA_EXTENSIONS, sha256_file, sniff_media


@dataclass(slots=True)
class ManifestItem:
    kind: str
    filename: str
    url: str | None = None
    video_url: str | None = None
    audio_url: str | None = None
    sha256: str | None = None


@dataclass(slots=True)
class ManifestDocument:
    version: int
    source: str
    items: list[ManifestItem]


class ByteBudget:
    def __init__(self, maximum: int | None) -> None:
        self.maximum = maximum
        self.used = 0
        self._lock = threading.Lock()

    def consume(self, amount: int) -> None:
        with self._lock:
            next_value = self.used + amount
            if self.maximum is not None and next_value > self.maximum:
                raise MediaPullerError(
                    ErrorCode.PARTIAL,
                    "Transfer byte budget exceeded.",
                    {"max_bytes": self.maximum, "transferred_bytes": self.used},
                )
            self.used = next_value


def _validate_http_url(value: str, field: str) -> str:
    canonicalize_url(value)
    parsed = urlsplit(value)
    if parsed.username or parsed.password:
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT, f"{field} must not contain URL credentials."
        )
    return value


def _ensure_public_destination(url: str) -> None:
    parsed = urlsplit(url)
    hostname = parsed.hostname
    if not hostname:
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT, "Direct media URL has no hostname."
        )
    try:
        addresses = {
            item[4][0]
            for item in socket.getaddrinfo(
                hostname,
                parsed.port or (443 if parsed.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
        }
    except socket.gaierror as exc:
        raise MediaPullerError(
            ErrorCode.DOWNLOAD_FAILED,
            "Direct media hostname could not be resolved.",
            {"exception": type(exc).__name__},
            retryable=True,
        ) from exc
    for address in addresses:
        if not ipaddress.ip_address(address).is_global:
            raise MediaPullerError(
                ErrorCode.INVALID_ARGUMENT,
                "Direct media URL resolves to a non-public network address.",
            )


def load_manifest(path: Path) -> ManifestDocument:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT, f"Manifest not found: {path}"
        ) from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT, f"Invalid manifest: {path}"
        ) from exc
    if not isinstance(payload, dict) or payload.get("version") != 1:
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT, "Manifest version must be 1."
        )
    source_value = _validate_http_url(str(payload.get("source") or ""), "source")
    source = canonicalize_url(source_value)
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise MediaPullerError(
            ErrorCode.INVALID_ARGUMENT, "Manifest items must be a non-empty array."
        )
    items: list[ManifestItem] = []
    seen_filenames: set[str] = set()
    for index, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            raise MediaPullerError(
                ErrorCode.INVALID_ARGUMENT, f"Manifest item {index} must be an object."
            )
        kind = str(raw.get("kind") or "file")
        filename = str(raw.get("filename") or "").strip()
        normalized_filename = filename.casefold()
        if normalized_filename in seen_filenames:
            raise MediaPullerError(
                ErrorCode.INVALID_ARGUMENT,
                f"Manifest filename is duplicated: {filename}",
            )
        seen_filenames.add(normalized_filename)
        if Path(filename).suffix.lower() not in MEDIA_EXTENSIONS:
            raise MediaPullerError(
                ErrorCode.INVALID_ARGUMENT,
                f"Manifest item {index} filename must use a supported media extension.",
            )
        expected_hash = raw.get("sha256")
        if expected_hash is not None:
            expected_hash = str(expected_hash).lower()
            if not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
                raise MediaPullerError(
                    ErrorCode.INVALID_ARGUMENT,
                    f"Manifest item {index} sha256 must be 64 hexadecimal characters.",
                )
        if kind == "file":
            url = _validate_http_url(str(raw.get("url") or ""), "url")
            items.append(
                ManifestItem(
                    kind=kind, filename=filename, url=url, sha256=expected_hash
                )
            )
        elif kind == "mux":
            if Path(filename).suffix.lower() != ".mp4":
                raise MediaPullerError(
                    ErrorCode.INVALID_ARGUMENT,
                    f"Manifest mux item {index} filename must end with .mp4.",
                )
            video_url = _validate_http_url(str(raw.get("video_url") or ""), "video_url")
            audio_url = _validate_http_url(str(raw.get("audio_url") or ""), "audio_url")
            items.append(
                ManifestItem(
                    kind=kind,
                    filename=filename,
                    video_url=video_url,
                    audio_url=audio_url,
                    sha256=expected_hash,
                )
            )
        else:
            raise MediaPullerError(
                ErrorCode.INVALID_ARGUMENT, f"Unsupported manifest kind: {kind}"
            )
    return ManifestDocument(version=1, source=source, items=items)


def _retry_after(headers: Any) -> int:
    try:
        value = int(headers.get("Retry-After", "1"))
    except (TypeError, ValueError):
        value = 1
    return max(1, min(value, 60))


def download_url(
    url: str,
    destination: Path,
    *,
    budget: ByteBudget,
    timeout_seconds: int,
    retries: int = 2,
    allow_private: bool = False,
) -> dict[str, Any]:
    if not allow_private:
        _ensure_public_destination(url)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if (
        destination.exists()
        and destination.stat().st_size > 0
        and sniff_media(destination)
    ):
        return {
            "path": str(destination),
            "status": "skipped",
            "bytes": destination.stat().st_size,
        }
    part = destination.with_name(destination.name + ".part")
    for attempt in range(retries + 1):
        existing = part.stat().st_size if part.exists() else 0
        headers = {
            "User-Agent": "media-puller/0.1 (+https://github.com/)",
            "Accept": "*/*",
        }
        if existing:
            headers["Range"] = f"bytes={existing}-"
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(
                request, timeout=min(timeout_seconds, 120)
            ) as response:
                status = getattr(response, "status", 200)
                append = existing > 0 and status == 206
                mode = "ab" if append else "wb"
                with part.open(mode) as handle:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        budget.consume(len(chunk))
                        handle.write(chunk)
                    handle.flush()
                    os.fsync(handle.fileno())
            if part.stat().st_size <= 0:
                raise MediaPullerError(
                    ErrorCode.DOWNLOAD_FAILED, "Downloaded file is empty."
                )
            if sniff_media(part) is None:
                raise MediaPullerError(
                    ErrorCode.VERIFY_FAILED, "Downloaded file is not recognized media."
                )
            os.replace(part, destination)
            return {
                "path": str(destination),
                "status": "downloaded",
                "bytes": destination.stat().st_size,
            }
        except urllib.error.HTTPError as exc:
            status_code = exc.code
            retry_wait = _retry_after(exc.headers)
            exc.close()
            if status_code in {401, 403}:
                raise MediaPullerError(
                    ErrorCode.AUTH_REQUIRED
                    if status_code == 401
                    else ErrorCode.BLOCKED_403,
                    f"HTTP {status_code} for direct media URL.",
                ) from exc
            if status_code == 429 and attempt < retries:
                time.sleep(retry_wait)
                continue
            if 500 <= status_code < 600 and attempt < retries:
                time.sleep(2**attempt)
                continue
            raise MediaPullerError(
                ErrorCode.DOWNLOAD_FAILED, f"HTTP {status_code} for direct media URL."
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt < retries:
                time.sleep(2**attempt)
                continue
            raise MediaPullerError(
                ErrorCode.DOWNLOAD_FAILED,
                "Direct media transfer failed.",
                {"exception": type(exc).__name__},
                retryable=True,
            ) from exc
    raise MediaPullerError(
        ErrorCode.DOWNLOAD_FAILED, "Direct media transfer exhausted retries."
    )


def _mux_item(
    item: ManifestItem,
    output_dir: Path,
    temp_dir: Path,
    ffmpeg: Path,
    budget: ByteBudget,
    timeout_seconds: int,
) -> dict[str, Any]:
    destination = safe_output_path(output_dir, item.filename)
    if (
        destination.exists()
        and destination.stat().st_size > 0
        and sniff_media(destination)
    ):
        return {
            "path": str(destination),
            "status": "skipped",
            "bytes": destination.stat().st_size,
        }
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(item.filename).stem)[:80] or "mux"
    video_path = temp_dir / f"{stem}.video.mp4"
    audio_path = temp_dir / f"{stem}.audio.m4a"
    assert item.video_url is not None and item.audio_url is not None
    download_url(
        item.video_url, video_path, budget=budget, timeout_seconds=timeout_seconds
    )
    download_url(
        item.audio_url, audio_path, budget=budget, timeout_seconds=timeout_seconds
    )
    part = destination.with_name(destination.name + ".part.mp4")
    completed = subprocess.run(
        [
            str(ffmpeg),
            "-y",
            "-v",
            "error",
            "-i",
            str(video_path),
            "-i",
            str(audio_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c",
            "copy",
            str(part),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        check=False,
        env=sanitized_environment(),
    )
    if completed.returncode != 0 or not part.exists() or sniff_media(part) is None:
        raise MediaPullerError(
            ErrorCode.DOWNLOAD_FAILED,
            "ffmpeg failed to mux Reddit video and audio.",
            {"stderr": completed.stderr.strip()[-500:]},
        )
    os.replace(part, destination)
    video_path.unlink(missing_ok=True)
    audio_path.unlink(missing_ok=True)
    return {
        "path": str(destination),
        "status": "downloaded",
        "bytes": destination.stat().st_size,
    }


def pull_manifest(
    document: ManifestDocument,
    *,
    output_dir: Path,
    temp_dir: Path,
    ffmpeg: Path | None,
    concurrency: int,
    max_bytes: int | None,
    timeout_seconds: int,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)
    budget = ByteBudget(max_bytes)
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    def worker(item: ManifestItem) -> dict[str, Any]:
        if item.kind == "file":
            assert item.url is not None
            result = download_url(
                item.url,
                safe_output_path(output_dir, item.filename),
                budget=budget,
                timeout_seconds=timeout_seconds,
            )
        else:
            if ffmpeg is None:
                raise MediaPullerError(
                    ErrorCode.BACKEND_UNAVAILABLE, "ffmpeg is required for mux items."
                )
            result = _mux_item(
                item, output_dir, temp_dir, ffmpeg, budget, timeout_seconds
            )
        if item.sha256:
            output_path = Path(result["path"])
            actual = sha256_file(output_path)
            if actual != item.sha256:
                if result["status"] == "downloaded":
                    output_path.unlink(missing_ok=True)
                raise MediaPullerError(
                    ErrorCode.VERIFY_FAILED,
                    "Downloaded media SHA256 does not match the manifest.",
                    {
                        "filename": item.filename,
                        "expected": item.sha256,
                        "actual": actual,
                    },
                )
            result["sha256"] = actual
        return result

    with ThreadPoolExecutor(max_workers=max(1, min(concurrency, 8))) as executor:
        futures = {executor.submit(worker, item): item for item in document.items}
        for future in as_completed(futures):
            item = futures[future]
            try:
                results.append(future.result())
            except MediaPullerError as exc:
                errors.append({"filename": item.filename, "error": exc.to_dict()})
            except Exception as exc:  # pragma: no cover - defensive boundary
                errors.append(
                    {
                        "filename": item.filename,
                        "error": {
                            "code": ErrorCode.INTERNAL_ERROR.value,
                            "message": type(exc).__name__,
                            "retryable": False,
                        },
                    }
                )
    return {
        "source": document.source,
        "requested": len(document.items),
        "completed": len(results),
        "downloaded": sum(1 for item in results if item["status"] == "downloaded"),
        "skipped": sum(1 for item in results if item["status"] == "skipped"),
        "transferred_bytes": budget.used,
        "errors": errors,
        "ok": not errors and len(results) == len(document.items),
    }
