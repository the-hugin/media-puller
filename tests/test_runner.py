from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from media_puller.models import CommandSpec
from media_puller.runner import CommandRunner, redact_command, sanitized_environment


class RunnerTests(unittest.TestCase):
    def test_redacts_secrets_and_url_queries(self) -> None:
        values = redact_command(
            [
                "tool",
                "--password",
                "secret",
                "https://example.test/file?signature=secret",
            ]
        )
        self.assertEqual(values[2], "<redacted>")
        self.assertEqual(values[3], "https://example.test/file")

    def test_sensitive_environment_is_not_forwarded(self) -> None:
        import os

        os.environ["MEDIA_PULLER_TEST_TOKEN"] = "secret"
        try:
            self.assertNotIn("MEDIA_PULLER_TEST_TOKEN", sanitized_environment())
        finally:
            os.environ.pop("MEDIA_PULLER_TEST_TOKEN", None)

    def test_command_result_and_timeout(self) -> None:
        runner = CommandRunner()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            success = runner.run(
                CommandSpec(
                    stage="success",
                    args=[sys.executable, "-c", "print('ok')"],
                    timeout_seconds=5,
                ),
                root / "run.log",
            )
            self.assertEqual(success.returncode, 0)
            self.assertIn("ok", success.tail)
            timeout = runner.run(
                CommandSpec(
                    stage="timeout",
                    args=[sys.executable, "-c", "import time; time.sleep(3)"],
                    timeout_seconds=1,
                ),
                root / "run.log",
            )
            self.assertTrue(timeout.timed_out)

    def test_external_backend_byte_budget_stops_process(self) -> None:
        runner = CommandRunner()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / "output"
            output.mkdir()
            script = (
                "from pathlib import Path; import time; "
                f"Path({str(output / 'large.bin')!r}).write_bytes(b'x' * 1048576); "
                "time.sleep(5)"
            )
            result = runner.run(
                CommandSpec(
                    stage="budget",
                    args=[sys.executable, "-c", script],
                    timeout_seconds=10,
                    budget_path=output,
                    max_new_bytes=1024,
                ),
                root / "budget.log",
            )
            self.assertTrue(result.budget_exceeded)


if __name__ == "__main__":
    unittest.main()
