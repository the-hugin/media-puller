from __future__ import annotations

from ..errors import ErrorCode, MediaPullerError
from ..models import CommandSpec, Platform, ProbeResult, PullRequest
from ..tools import ToolRegistry
from ..urls import instagram_profile
from .base import Adapter, AdapterContext


class InstagramAdapter(Adapter):
    platform = Platform.INSTAGRAM
    backend = "instaloader"
    tool_name = "instaloader"

    def probe(self, target: str, tools: ToolRegistry) -> ProbeResult:
        instagram_profile(target)
        available = tools.resolve(self.tool_name) is not None
        warnings = [
            "Anonymous Instagram access can return 403; use a user-managed session when coverage matters."
        ]
        return ProbeResult(
            target=target,
            platform=self.platform,
            backend=self.backend,
            ready=available,
            auth="anonymous or user-managed Instaloader session",
            capabilities=[
                "profile",
                "posts",
                "reels",
                "igtv",
                "resume",
                "profile-picture",
            ],
            missing_tools=[] if available else [self.tool_name],
            warnings=warnings,
            next_action=None if available else "Install or configure instaloader.",
        )

    def plan(self, request: PullRequest, context: AdapterContext) -> list[CommandSpec]:
        try:
            executable = context.tools.require(self.tool_name)
        except FileNotFoundError as exc:
            raise MediaPullerError(
                ErrorCode.BACKEND_UNAVAILABLE, "instaloader is not installed."
            ) from exc
        profile = instagram_profile(request.target)
        if request.max_items is not None:
            raise MediaPullerError(
                ErrorCode.INVALID_ARGUMENT,
                "Instaloader does not enforce --count for profile downloads; omit max-items for complete coverage.",
            )
        args = [
            str(executable),
            "--dirname-pattern",
            str(request.output_dir),
            "--filename-pattern",
            "{shortcode}_{date_utc:%Y%m%dT%H%M%SZ}_{typename}",
            "--resume-prefix",
            str(context.job_dir / "instagram-resume"),
            "--no-captions",
            "--no-metadata-json",
            "--sanitize-paths",
            "--quiet",
            "--abort-on",
            "401,403",
            "--max-connection-attempts",
            "2",
            "--request-timeout",
            "60",
            "--reels",
            "--igtv",
        ]
        if not request.include_profile_pic:
            args.append("--no-profile-pic")
        if request.include_ephemeral:
            args.extend(["--stories", "--highlights"])
        if request.login:
            args.extend(["--login", request.login])
        if request.sessionfile:
            args.extend(["--sessionfile", str(request.sessionfile)])
        args.append(profile)
        return [
            CommandSpec(
                stage="instagram-download",
                args=args,
                timeout_seconds=request.timeout_seconds,
                budget_path=request.output_dir,
                max_new_bytes=request.max_bytes,
            )
        ]
