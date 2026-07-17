from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from media_puller.models import JobStatus
from media_puller.store import JobStore


class StoreTests(unittest.TestCase):
    def test_job_round_trip_and_transition(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            store = JobStore(Path(temporary))
            job = store.create(
                platform="telegram",
                backend="tdl",
                target="https://t.me/example",
                output_dir=Path(temporary) / "output",
                options={"timeout_seconds": 10},
            )
            updated = store.update(job.id, status=JobStatus.SUCCEEDED, exit_code=0)
            self.assertEqual(updated.status, "succeeded")
            self.assertEqual(store.get(job.id).options["timeout_seconds"], 10)
            self.assertEqual(len(store.list()), 1)

    def test_public_job_dict_does_not_expose_session_values(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            store = JobStore(Path(temporary))
            job = store.create(
                platform="instagram",
                backend="instaloader",
                target="https://instagram.com/example",
                output_dir=Path(temporary) / "output",
                options={"login": "private-name", "sessionfile": "secret-path"},
            )
            payload = job.to_dict()
            self.assertNotIn("login", payload["options"])
            self.assertNotIn("sessionfile", payload["options"])
            self.assertTrue(payload["options"]["login_configured"])
            self.assertTrue(payload["options"]["sessionfile_configured"])


if __name__ == "__main__":
    unittest.main()
