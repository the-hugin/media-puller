from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from .runner import sanitized_environment


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".mkv", ".m4v", ".avi"}
MEDIA_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def sniff_media(path: Path) -> str | None:
    try:
        with path.open("rb") as handle:
            header = handle.read(32)
    except OSError:
        return None
    if header.startswith(b"\xff\xd8\xff"):
        return "image"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image"
    if header[:6] in {b"GIF87a", b"GIF89a"}:
        return "image"
    if header.startswith(b"BM"):
        return "image"
    if header.startswith((b"II*\x00", b"MM\x00*")):
        return "image"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "image"
    if len(header) >= 12 and header[4:8] == b"ftyp":
        return "video"
    if header.startswith(b"\x1a\x45\xdf\xa3"):
        return "video"
    if header.startswith(b"RIFF") and header[8:12] == b"AVI ":
        return "video"
    return None


def iter_files(root: Path) -> Iterator[Path]:
    if root.is_file():
        yield root
        return
    for path in sorted(root.rglob("*")):
        if path.is_file():
            yield path


def _ffprobe(
    path: Path, executable: Path, timeout_seconds: int = 30
) -> tuple[bool, dict[str, Any] | None, str | None]:
    try:
        completed = subprocess.run(
            [
                str(executable),
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name,width,height,duration:format=duration,size",
                "-of",
                "json",
                str(path),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
            env=sanitized_environment(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, None, type(exc).__name__
    if completed.returncode != 0:
        return False, None, completed.stderr.strip()[-500:]
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return False, None, "invalid ffprobe JSON"
    if not payload.get("streams"):
        return False, payload, "ffprobe found no streams"
    return True, payload, None


def _deep_decode(
    path: Path, ffmpeg: Path, timeout_seconds: int = 600
) -> tuple[bool, str | None]:
    try:
        completed = subprocess.run(
            [str(ffmpeg), "-v", "error", "-i", str(path), "-f", "null", "-"],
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
    except subprocess.TimeoutExpired:
        return False, "deep decode timed out"
    except OSError as exc:
        return False, type(exc).__name__
    if completed.returncode != 0:
        return False, completed.stderr.strip()[-500:]
    return True, None


@dataclass(slots=True)
class VerificationOptions:
    ffprobe: Path | None = None
    ffmpeg: Path | None = None
    deep: bool = False
    hashes: bool = False


def verify_path(root: Path, options: VerificationOptions) -> dict[str, Any]:
    resolved = root.expanduser().resolve()
    result: dict[str, Any] = {
        "path": str(resolved),
        "ok": True,
        "files": 0,
        "bytes": 0,
        "images": 0,
        "videos": 0,
        "invalid": [],
        "unexpected": [],
        "records": [],
        "verification": "ffprobe" if options.ffprobe else "magic",
        "deep": options.deep,
    }
    if not resolved.exists():
        result["ok"] = False
        result["invalid"].append(
            {"path": str(resolved), "reason": "path does not exist"}
        )
        return result

    for path in iter_files(resolved):
        relative = path.name if resolved.is_file() else str(path.relative_to(resolved))
        if path.suffix.lower() == ".part" or ".part." in path.name.lower():
            result["unexpected"].append({"path": relative, "reason": "partial file"})
            continue
        if path.suffix.lower() not in MEDIA_EXTENSIONS:
            result["unexpected"].append(
                {"path": relative, "reason": "non-media extension"}
            )
            continue
        try:
            size = path.stat().st_size
        except OSError as exc:
            result["invalid"].append({"path": relative, "reason": type(exc).__name__})
            continue
        media_type = sniff_media(path)
        if size <= 0 or media_type is None:
            result["invalid"].append(
                {"path": relative, "reason": "empty or unrecognized media header"}
            )
            continue
        expected_type = "image" if path.suffix.lower() in IMAGE_EXTENSIONS else "video"
        if media_type != expected_type:
            result["invalid"].append(
                {"path": relative, "reason": "extension and media header disagree"}
            )
            continue
        probe_payload = None
        if options.ffprobe:
            probe_ok, probe_payload, error = _ffprobe(path, options.ffprobe)
            if not probe_ok:
                result["invalid"].append(
                    {"path": relative, "reason": error or "ffprobe failed"}
                )
                continue
            if not any(
                stream.get("codec_type") == "video"
                for stream in probe_payload.get("streams", [])
            ):
                result["invalid"].append(
                    {"path": relative, "reason": "ffprobe found no visual stream"}
                )
                continue
        if options.deep:
            if options.ffmpeg is None:
                result["invalid"].append(
                    {"path": relative, "reason": "ffmpeg unavailable for deep decode"}
                )
                continue
            decode_ok, error = _deep_decode(path, options.ffmpeg)
            if not decode_ok:
                result["invalid"].append(
                    {"path": relative, "reason": error or "decode failed"}
                )
                continue

        record: dict[str, Any] = {
            "path": relative,
            "bytes": size,
            "media_type": media_type,
        }
        if probe_payload is not None:
            record["probe"] = probe_payload
        if options.hashes:
            record["sha256"] = sha256_file(path)
        result["records"].append(record)
        result["files"] += 1
        result["bytes"] += size
        result["images" if media_type == "image" else "videos"] += 1

    result["ok"] = (
        not result["invalid"] and not result["unexpected"] and result["files"] > 0
    )
    if not options.hashes:
        result.pop("records", None)
    return result
