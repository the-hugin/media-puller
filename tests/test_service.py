from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from media_puller.config import AppConfig
from media_puller.models import JobStatus
from media_puller.service import MediaPullerService


class ServiceTests(unittest.TestCase):
    def test_receipt_is_atomic_and_excludes_session_values(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            service = MediaPullerService(AppConfig(state_dir=root / "state"))
            job = service.store.create(
                platform="instagram",
                backend="instaloader",
                target="https://instagram.com/example",
                output_dir=root / "output",
                options={
                    "login": "private-name",
                    "sessionfile": "secret-path",
                    "max_items": 1,
                    "verify": True,
                },
            )
            job = service.store.update(
                job.id, status=JobStatus.SUCCEEDED, exit_code=0
            )
            receipt_path = service._write_receipt(
                job,
                stages=[{"stage": "test", "exit_code": 0}],
                verification={
                    "ok": True,
                    "files": 1,
                    "bytes": 10,
                    "images": 1,
                    "videos": 0,
                    "invalid": [],
                    "unexpected": [],
                },
            )
            payload = json.loads(receipt_path.read_text(encoding="utf-8"))
            rendered = json.dumps(payload)
            self.assertEqual(payload["schema_version"], 1)
            self.assertEqual(payload["verification"]["files"], 1)
            self.assertNotIn("private-name", rendered)
            self.assertNotIn("secret-path", rendered)
            self.assertFalse(receipt_path.with_suffix(".json.part").exists())


if __name__ == "__main__":
    unittest.main()
