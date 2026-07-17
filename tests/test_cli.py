from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from media_puller.cli import run


class CliTests(unittest.TestCase):
    def test_probe_emits_single_json_envelope(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "config.json"
            config.write_text(
                json.dumps(
                    {
                        "state_dir": str(root / "state"),
                        "tools": {"tdl": str(root / "missing.exe")},
                    }
                ),
                encoding="utf-8",
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                exit_code = run(
                    [
                        "--config",
                        str(config),
                        "probe",
                        "https://t.me/example?secret=1",
                        "--json",
                    ]
                )
            payload = json.loads(output.getvalue())
            self.assertEqual(exit_code, 0)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["schema_version"], 1)
            self.assertEqual(payload["data"]["target"], "https://t.me/example")
            self.assertFalse(payload["data"]["ready"])

    def test_verify_failure_has_nonzero_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                exit_code = run(
                    [
                        "--state-dir",
                        str(root / "state"),
                        "verify",
                        str(root / "missing"),
                        "--json",
                    ]
                )
            payload = json.loads(output.getvalue())
            self.assertNotEqual(exit_code, 0)
            self.assertEqual(payload["schema_version"], 1)
            self.assertEqual(payload["error"]["code"], "VERIFY_FAILED")

    def test_pull_dry_run_is_write_free_and_redacts_session(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tool = root / "instaloader.exe"
            tool.write_bytes(b"placeholder")
            config = root / "config.json"
            config.write_text(
                json.dumps(
                    {
                        "state_dir": str(root / "state"),
                        "tools": {"instaloader": str(tool)},
                    }
                ),
                encoding="utf-8",
            )
            output_dir = root / "output"
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                exit_code = run(
                    [
                        "--config",
                        str(config),
                        "pull",
                        "https://instagram.com/example?tracking=1",
                        "--output",
                        str(output_dir),
                        "--login",
                        "example-user",
                        "--sessionfile",
                        str(root / "secret-session"),
                        "--dry-run",
                        "--json",
                    ]
                )
            payload = json.loads(output.getvalue())
            rendered = json.dumps(payload)
            self.assertEqual(exit_code, 0)
            self.assertTrue(payload["data"]["dry_run"])
            self.assertFalse(payload["data"]["writes"])
            self.assertFalse(output_dir.exists())
            self.assertFalse((root / "state").exists())
            self.assertNotIn("example-user", rendered)
            self.assertNotIn("secret-session", rendered)

    def test_status_reports_progress_for_existing_job(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state = root / "state"
            from media_puller.store import JobStore

            job = JobStore(state).create(
                platform="telegram",
                backend="tdl",
                target="https://t.me/example",
                output_dir=root / "output",
                options={},
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                exit_code = run(
                    [
                        "--state-dir",
                        str(state),
                        "status",
                        job.id,
                        "--json",
                    ]
                )
            payload = json.loads(output.getvalue())
            self.assertEqual(exit_code, 0)
            self.assertEqual(payload["data"]["job"]["id"], job.id)
            self.assertFalse(payload["data"]["progress"]["exists"])


if __name__ == "__main__":
    unittest.main()
