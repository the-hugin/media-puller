from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from media_puller.config import AppConfig
from media_puller.errors import ErrorCode, MediaPullerError
from media_puller.tools import ToolRegistry


class ToolRegistryTests(unittest.TestCase):
    def test_expected_sha256_is_reported_and_enforced(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tool = root / "tdl.exe"
            tool.write_bytes(b"placeholder")
            actual = hashlib.sha256(b"placeholder").hexdigest()
            config = AppConfig(
                state_dir=root / "state",
                tools={"tdl": str(tool)},
                expected_sha256={"tdl": actual},
            )
            info = ToolRegistry(config).inspect("tdl").to_dict()
            self.assertEqual(info["sha256"], actual)
            self.assertTrue(info["hash_match"])

            config.expected_versions["tdl"] = "0.20.3"
            with self.assertRaises(MediaPullerError) as raised:
                ToolRegistry(config).require("tdl")
            self.assertEqual(raised.exception.code, ErrorCode.BACKEND_UNAVAILABLE)

            config.expected_versions.clear()
            config.expected_sha256["tdl"] = "0" * 64
            with self.assertRaises(MediaPullerError) as raised:
                ToolRegistry(config).require("tdl")
            self.assertEqual(raised.exception.code, ErrorCode.BACKEND_UNAVAILABLE)


if __name__ == "__main__":
    unittest.main()
