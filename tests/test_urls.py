from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from media_puller.errors import MediaPullerError
from media_puller.models import Platform
from media_puller.urls import (
    canonicalize_url,
    detect_platform,
    instagram_profile,
    safe_output_path,
    telegram_target,
)


class UrlTests(unittest.TestCase):
    def test_detects_supported_platforms_and_strips_query(self) -> None:
        self.assertEqual(detect_platform("https://t.me/example"), Platform.TELEGRAM)
        self.assertEqual(
            detect_platform("https://www.instagram.com/example/"), Platform.INSTAGRAM
        )
        self.assertEqual(
            detect_platform("https://reddit.com/user/example"), Platform.REDDIT
        )
        self.assertEqual(
            canonicalize_url("https://t.me/example?token=secret#x"),
            "https://t.me/example",
        )

    def test_target_extractors(self) -> None:
        self.assertEqual(
            instagram_profile("https://instagram.com/example_creator"),
            "example_creator",
        )
        self.assertEqual(telegram_target("https://t.me/channel"), ("channel", False))
        self.assertEqual(telegram_target("https://t.me/channel/123"), ("channel", True))
        self.assertEqual(telegram_target("https://t.me/c/123/456"), ("c", True))

    def test_safe_output_path_blocks_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertEqual(
                safe_output_path(root, "ok.jpg"), root.resolve() / "ok.jpg"
            )
            with self.assertRaises(MediaPullerError):
                safe_output_path(root, "../renamed.jpg")
            with self.assertRaises(MediaPullerError):
                safe_output_path(root, "")


if __name__ == "__main__":
    unittest.main()
