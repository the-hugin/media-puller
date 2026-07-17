from __future__ import annotations

from ..errors import ErrorCode, MediaPullerError
from ..models import CommandSpec, Platform, ProbeResult, PullRequest
from ..tools import ToolRegistry
from .base import Adapter, AdapterContext


class RedditAdapter(Adapter):
    platform = Platform.REDDIT
    backend = "gallery-dl"
    tool_name = "gallery-dl"

    def probe(self, target: str, tools: ToolRegistry) -> ProbeResult:
        available = tools.resolve(self.tool_name) is not None
        warnings = [
            "The gallery-dl route is opt-in until Reddit video+audio coverage is live-validated."
        ]
        missing = [] if available else [self.tool_name]
        if not available:
            warnings.append(
                "Use managed-browser discovery plus pull-manifest when Reddit blocks anonymous API access."
            )
        return ProbeResult(
            target=target,
            platform=self.platform,
            backend="manifest",
            ready=False,
            auth="anonymous first; managed browser fallback without cookie export",
            capabilities=["profile", "posts", "galleries", "archive", "range"],
            missing_tools=missing,
            warnings=warnings,
            next_action="Discover public media in a managed browser and run pull-manifest.",
        )

    def plan(self, request: PullRequest, context: AdapterContext) -> list[CommandSpec]:
        if request.backend == "auto":
            raise MediaPullerError(
                ErrorCode.BACKEND_UNAVAILABLE,
                "Reddit auto mode requires managed-browser discovery plus pull-manifest.",
                {"fallback": "pull-manifest"},
            )
        try:
            executable = context.tools.require(self.tool_name)
        except FileNotFoundError as exc:
            raise MediaPullerError(
                ErrorCode.BACKEND_UNAVAILABLE,
                "gallery-dl is unavailable; use pull-manifest after managed-browser discovery.",
                {"fallback": "pull-manifest"},
            ) from exc
        args = [
            str(executable),
            "--dest",
            str(request.output_dir),
            "--download-archive",
            str(context.job_dir / "gallery-dl-archive.sqlite3"),
            "--no-mtime",
            "--retries",
            "2",
        ]
        if request.max_items is not None:
            args.extend(["--range", f"1-{request.max_items}"])
        args.append(request.target)
        return [
            CommandSpec(
                stage="reddit-download",
                args=args,
                timeout_seconds=request.timeout_seconds,
                budget_path=request.output_dir,
                max_new_bytes=request.max_bytes,
            )
        ]
