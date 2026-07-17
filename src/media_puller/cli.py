from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from . import SCHEMA_VERSION, __version__
from .config import load_config
from .errors import ErrorCode, MediaPullerError
from .models import PullRequest
from .service import MediaPullerService


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def _media_types(value: str) -> tuple[str, ...]:
    tokens = tuple(
        dict.fromkeys(
            token.strip().lower() for token in value.split(",") if token.strip()
        )
    )
    if not tokens or not set(tokens).issubset({"image", "video"}):
        raise argparse.ArgumentTypeError("media types must contain image and/or video")
    return tokens


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="media-puller", description="Agent-first media acquisition CLI"
    )
    parser.add_argument("--config", type=Path, help="Local JSON config path")
    parser.add_argument(
        "--state-dir", type=Path, help="Override local job/auth state directory"
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser(
        "doctor", help="Inspect backend availability and versions"
    )
    doctor.add_argument("--json", action="store_true")

    probe = subparsers.add_parser(
        "probe", help="Detect target platform and acquisition route"
    )
    probe.add_argument("target")
    probe.add_argument("--json", action="store_true")

    auth = subparsers.add_parser("auth", help="Run user-managed backend authentication")
    auth.add_argument("platform", choices=["telegram"])
    auth.add_argument("--from-desktop", action="store_true", required=True)
    auth.add_argument("--desktop-path", type=Path)
    auth.add_argument("--json", action="store_true")

    pull = subparsers.add_parser(
        "pull", help="Download all selected media from a supported URL"
    )
    pull.add_argument("target")
    pull.add_argument("--output", type=Path, required=True)
    pull.add_argument("--backend", default="auto")
    pull.add_argument("--timeout", type=_positive_int, default=21_600)
    pull.add_argument("--max-items", type=_positive_int)
    pull.add_argument("--max-bytes", type=_positive_int)
    pull.add_argument("--concurrency", type=_positive_int, default=4)
    pull.add_argument("--media-types", type=_media_types, default=("image", "video"))
    pull.add_argument("--no-profile-pic", action="store_true")
    pull.add_argument("--include-ephemeral", action="store_true")
    pull.add_argument("--login")
    pull.add_argument("--sessionfile", type=Path)
    pull.add_argument("--no-verify", action="store_true")
    pull.add_argument(
        "--dry-run", action="store_true", help="Show the bounded backend plan"
    )
    pull.add_argument("--json", action="store_true")

    resume = subparsers.add_parser("resume", help="Resume a previous job")
    resume.add_argument("job_id")
    resume.add_argument("--json", action="store_true")

    verify = subparsers.add_parser("verify", help="Validate media files")
    verify.add_argument("path", type=Path)
    verify.add_argument("--deep", action="store_true")
    verify.add_argument("--hashes", action="store_true")
    verify.add_argument("--json", action="store_true")

    manifest = subparsers.add_parser(
        "pull-manifest",
        help="Download public direct media URLs from a browser-produced manifest",
    )
    manifest.add_argument("manifest", type=Path)
    manifest.add_argument("--output", type=Path, required=True)
    manifest.add_argument("--timeout", type=_positive_int, default=21_600)
    manifest.add_argument("--max-items", type=_positive_int)
    manifest.add_argument("--max-bytes", type=_positive_int)
    manifest.add_argument("--concurrency", type=_positive_int, default=4)
    manifest.add_argument("--no-verify", action="store_true")
    manifest.add_argument("--json", action="store_true")

    jobs = subparsers.add_parser("jobs", help="List recent jobs")
    jobs.add_argument("--limit", type=_positive_int, default=20)
    jobs.add_argument("--json", action="store_true")

    status = subparsers.add_parser("status", help="Show job progress and receipt")
    status.add_argument("job_id")
    status.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any], json_mode: bool) -> None:
    if json_mode:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        return
    if payload.get("ok") is False and payload.get("error"):
        error = payload["error"]
        print(f"{error['code']}: {error['message']}", file=sys.stderr)
        return
    data = payload.get("data", payload)
    print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))


def run(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    json_mode = bool(getattr(args, "json", False))
    try:
        config = load_config(args.config, args.state_dir)
        service = MediaPullerService(config)
        if args.command == "doctor":
            data = service.doctor()
        elif args.command == "probe":
            data = service.probe(args.target)
        elif args.command == "auth":
            data = service.auth_telegram(args.desktop_path)
        elif args.command == "pull":
            request = PullRequest(
                    target=args.target,
                    output_dir=args.output,
                    backend=args.backend,
                    timeout_seconds=args.timeout,
                    max_items=args.max_items,
                    max_bytes=args.max_bytes,
                    concurrency=max(1, min(args.concurrency, 8)),
                    media_types=args.media_types,
                    include_profile_pic=not args.no_profile_pic,
                    include_ephemeral=args.include_ephemeral,
                    login=args.login,
                    sessionfile=args.sessionfile,
                    verify=not args.no_verify,
                )
            data = service.plan_pull(request) if args.dry_run else service.pull(request)
        elif args.command == "resume":
            data = service.resume(args.job_id)
        elif args.command == "verify":
            data = service.verify(args.path, deep=args.deep, hashes=args.hashes)
            if not data["ok"]:
                raise MediaPullerError(
                    ErrorCode.VERIFY_FAILED, "Media verification failed.", data
                )
        elif args.command == "pull-manifest":
            data = service.pull_manifest(
                args.manifest,
                args.output,
                concurrency=max(1, min(args.concurrency, 8)),
                max_items=args.max_items,
                max_bytes=args.max_bytes,
                timeout_seconds=args.timeout,
                verify=not args.no_verify,
            )
        elif args.command == "jobs":
            data = {"jobs": [job.to_dict() for job in service.store.list(args.limit)]}
        elif args.command == "status":
            data = service.status(args.job_id)
        else:  # pragma: no cover - argparse guarantees a known command
            raise MediaPullerError(ErrorCode.INVALID_ARGUMENT, "Unknown command.")
        _emit(
            {
                "schema_version": SCHEMA_VERSION,
                "ok": True,
                "command": args.command,
                "data": data,
            },
            json_mode,
        )
        return 0
    except MediaPullerError as exc:
        _emit(
            {
                "schema_version": SCHEMA_VERSION,
                "ok": False,
                "command": args.command,
                "error": exc.to_dict(),
            },
            json_mode,
        )
        return exc.exit_code
    except Exception as exc:  # pragma: no cover - final safety boundary
        error = MediaPullerError(
            ErrorCode.INTERNAL_ERROR,
            "Unexpected internal error.",
            {"exception": type(exc).__name__},
        )
        _emit(
            {
                "schema_version": SCHEMA_VERSION,
                "ok": False,
                "command": args.command,
                "error": error.to_dict(),
            },
            json_mode,
        )
        return error.exit_code


def main(argv: Sequence[str] | None = None) -> None:
    raise SystemExit(run(argv))
