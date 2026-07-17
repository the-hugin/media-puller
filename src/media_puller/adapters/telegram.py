from __future__ import annotations

from pathlib import Path

from ..errors import ErrorCode, MediaPullerError
from ..models import CommandSpec, Platform, ProbeResult, PullRequest
from ..tools import ToolRegistry
from ..urls import telegram_target
from .base import Adapter, AdapterContext


IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "webp", "gif", "bmp", "tif", "tiff")
VIDEO_EXTENSIONS = ("mp4", "webm", "mov", "mkv", "m4v")


class TelegramAdapter(Adapter):
    platform = Platform.TELEGRAM
    backend = "tdl"
    tool_name = "tdl"

    def probe(self, target: str, tools: ToolRegistry) -> ProbeResult:
        telegram_target(target)
        available = tools.resolve(self.tool_name) is not None
        return ProbeResult(
            target=target,
            platform=self.platform,
            backend=self.backend,
            ready=available,
            auth="user-managed Telegram Desktop import; session status is checked on pull",
            capabilities=[
                "full-chat",
                "message-url",
                "resume",
                "albums",
                "photo",
                "video",
            ],
            missing_tools=[] if available else [self.tool_name],
            next_action=(
                "Run auth telegram --from-desktop only if pull returns AUTH_REQUIRED."
                if available
                else "Configure MEDIA_PULLER_TDL or .media-puller.local.json."
            ),
        )

    def lock_name(self, context: AdapterContext) -> str:
        safe_namespace = "".join(
            char if char.isalnum() or char in "-_" else "_"
            for char in context.config.tdl_namespace
        )
        return f"tdl-{safe_namespace}"

    def plan(self, request: PullRequest, context: AdapterContext) -> list[CommandSpec]:
        try:
            executable = context.tools.require(self.tool_name)
        except FileNotFoundError as exc:
            raise MediaPullerError(
                ErrorCode.BACKEND_UNAVAILABLE, "tdl is not configured."
            ) from exc

        chat, is_message = telegram_target(request.target)
        if not context.dry_run:
            context.config.tdl_storage_dir.parent.mkdir(parents=True, exist_ok=True)
        common = [
            "--storage",
            context.config.tdl_storage_arg,
            "--ns",
            context.config.tdl_namespace,
        ]
        included: list[str] = []
        if "image" in request.media_types:
            included.extend(IMAGE_EXTENSIONS)
        if "video" in request.media_types:
            included.extend(VIDEO_EXTENSIONS)
        include_args = ["--include", ",".join(included)] if included else []
        transfer_args = [
            "--dir",
            str(request.output_dir),
            "--group",
            "--skip-same",
            "--rewrite-ext",
            "--limit",
            str(max(1, min(request.concurrency, 8))),
            "--threads",
            "4",
            *include_args,
            *common,
        ]

        if is_message:
            return [
                CommandSpec(
                    stage="telegram-download",
                    args=[
                        str(executable),
                        "download",
                        "--url",
                        request.target,
                        *transfer_args,
                    ],
                    timeout_seconds=request.timeout_seconds,
                    budget_path=request.output_dir,
                    max_new_bytes=request.max_bytes,
                )
            ]

        export_path = context.job_dir / "telegram-export.json"
        commands: list[CommandSpec] = []
        if not context.resume or not export_path.exists():
            export_args = [
                str(executable),
                "chat",
                "export",
                "--chat",
                chat,
                "--output",
                str(export_path),
            ]
            if request.max_items is not None:
                export_args.extend(
                    ["--type", "last", "--input", str(request.max_items)]
                )
            export_args.extend(common)
            commands.append(
                CommandSpec(
                    stage="telegram-export",
                    args=export_args,
                    timeout_seconds=min(request.timeout_seconds, 1_800),
                )
            )
        commands.append(
            CommandSpec(
                stage="telegram-download",
                args=[
                    str(executable),
                    "download",
                    "--file",
                    str(export_path),
                    *transfer_args,
                ],
                timeout_seconds=request.timeout_seconds,
                budget_path=request.output_dir,
                max_new_bytes=request.max_bytes,
            )
        )
        return commands

    def auth_command(
        self, context: AdapterContext, desktop_path: Path | None = None
    ) -> list[str]:
        try:
            executable = context.tools.require(self.tool_name)
        except FileNotFoundError as exc:
            raise MediaPullerError(
                ErrorCode.BACKEND_UNAVAILABLE, "tdl is not configured."
            ) from exc
        context.config.tdl_storage_dir.parent.mkdir(parents=True, exist_ok=True)
        args = [str(executable), "login", "--type", "desktop"]
        if desktop_path:
            args.extend(["--desktop", str(desktop_path)])
        args.extend(
            [
                "--storage",
                context.config.tdl_storage_arg,
                "--ns",
                context.config.tdl_namespace,
            ]
        )
        return args
