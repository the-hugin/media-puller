from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from media_puller.adapters.base import AdapterContext, classify_backend_failure
from media_puller.adapters.instagram import InstagramAdapter
from media_puller.adapters.reddit import RedditAdapter
from media_puller.adapters.telegram import TelegramAdapter
from media_puller.config import AppConfig
from media_puller.errors import ErrorCode, MediaPullerError
from media_puller.models import CommandResult, PullRequest
from media_puller.tools import ToolRegistry


class AdapterTests(unittest.TestCase):
    def _context(self, root: Path, tool: str) -> AdapterContext:
        executable = root / f"{tool}.exe"
        executable.write_bytes(b"placeholder")
        config = AppConfig(state_dir=root / "state", tools={tool: str(executable)})
        return AdapterContext(
            config=config,
            tools=ToolRegistry(config),
            job_id="job-1",
            job_dir=root / "state" / "jobs" / "job-1",
        )

    def test_telegram_full_chat_is_export_then_download(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            context = self._context(root, "tdl")
            context.job_dir.mkdir(parents=True)
            commands = TelegramAdapter().plan(
                PullRequest(target="https://t.me/example", output_dir=root / "out"),
                context,
            )
            self.assertEqual(
                [item.stage for item in commands],
                ["telegram-export", "telegram-download"],
            )
            self.assertIn("--skip-same", commands[1].args)
            self.assertIn("--storage", commands[1].args)

    def test_instagram_outputs_media_only_flags(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            context = self._context(root, "instaloader")
            commands = InstagramAdapter().plan(
                PullRequest(
                    target="https://instagram.com/example", output_dir=root / "out"
                ),
                context,
            )
            args = commands[0].args
            self.assertIn("--no-captions", args)
            self.assertIn("--no-metadata-json", args)
            self.assertIn("--reels", args)
            self.assertIn("--abort-on", args)

    def test_reddit_requires_gallery_dl(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = AppConfig(
                state_dir=root / "state",
                tools={"gallery-dl": str(root / "missing-gallery-dl.exe")},
            )
            context = AdapterContext(config, ToolRegistry(config), "job", root / "job")
            with self.assertRaises(MediaPullerError) as raised:
                RedditAdapter().plan(
                    PullRequest(
                        target="https://reddit.com/user/example",
                        output_dir=root / "out",
                    ),
                    context,
                )
            self.assertEqual(raised.exception.code, ErrorCode.BACKEND_UNAVAILABLE)

    def test_false_success_403_is_classified(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result = CommandResult(
                stage="reddit",
                returncode=0,
                duration_seconds=1.0,
                timed_out=False,
                budget_exceeded=False,
                log_path=Path(temporary) / "log",
                tail="Failed to process: 403 Client Error: Blocked",
            )
            error = classify_backend_failure(result, "scrapi-reddit")
            self.assertEqual(error.code, ErrorCode.BLOCKED_403)

    def test_network_security_block_is_terminal(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result = CommandResult(
                stage="reddit",
                returncode=4,
                duration_seconds=1.0,
                timed_out=False,
                budget_exceeded=False,
                log_path=Path(temporary) / "log",
                tail="You've been blocked by network security.",
            )
            error = classify_backend_failure(result, "gallery-dl")
            self.assertEqual(error.code, ErrorCode.BLOCKED_403)
            self.assertFalse(error.retryable)


if __name__ == "__main__":
    unittest.main()
