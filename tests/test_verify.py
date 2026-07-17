from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from media_puller.verify import VerificationOptions, sha256_file, verify_path


class VerifyTests(unittest.TestCase):
    def test_magic_verification_and_unexpected_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image = root / "image.jpg"
            image.write_bytes(b"\xff\xd8\xff" + b"data")
            result = verify_path(root, VerificationOptions(hashes=True))
            self.assertTrue(result["ok"])
            self.assertEqual(result["images"], 1)
            self.assertEqual(result["records"][0]["sha256"], sha256_file(image))
            (root / "sidecar.json").write_text("{}", encoding="utf-8")
            result = verify_path(root, VerificationOptions())
            self.assertFalse(result["ok"])
            self.assertEqual(len(result["unexpected"]), 1)


if __name__ == "__main__":
    unittest.main()
