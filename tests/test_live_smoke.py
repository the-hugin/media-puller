from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from media_puller.config import AppConfig
from media_puller.service import MediaPullerService


@unittest.skipUnless(
    os.environ.get("MEDIA_PULLER_LIVE_MEDIA_URL"),
    "set MEDIA_PULLER_LIVE_MEDIA_URL to opt in",
)
class PublicLiveSmokeTests(unittest.TestCase):
    def test_public_manifest_download_and_receipt(self) -> None:
        media_url = os.environ["MEDIA_PULLER_LIVE_MEDIA_URL"]
        filename = os.environ.get("MEDIA_PULLER_LIVE_FILENAME", "smoke.jpg")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = root / "manifest.json"
            manifest.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "source": "https://example.invalid/live-smoke",
                        "items": [
                            {"kind": "file", "url": media_url, "filename": filename}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            service = MediaPullerService(AppConfig(state_dir=root / "state"))
            result = service.pull_manifest(
                manifest,
                root / "output",
                concurrency=1,
                max_items=1,
                max_bytes=100 * 1024 * 1024,
                timeout_seconds=120,
                verify=True,
            )
            self.assertEqual(result["job"]["status"], "succeeded")
            self.assertTrue(Path(result["receipt"]).is_file())


if __name__ == "__main__":
    unittest.main()
