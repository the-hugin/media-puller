from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from media_puller.errors import ErrorCode, MediaPullerError
from media_puller.locks import backend_lock


class LockTests(unittest.TestCase):
    def test_second_consumer_is_rejected_and_lock_releases(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "tdl.lock"
            with backend_lock(path, "tdl"):
                with self.assertRaises(MediaPullerError) as raised:
                    with backend_lock(path, "tdl"):
                        pass
                self.assertEqual(raised.exception.code, ErrorCode.BACKEND_BUSY)
            with backend_lock(path, "tdl"):
                self.assertTrue(path.exists())
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
