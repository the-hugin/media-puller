from __future__ import annotations

import json
import threading
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from media_puller.errors import ErrorCode, MediaPullerError
from media_puller.manifest import ByteBudget, download_url, load_manifest


class _Handler(BaseHTTPRequestHandler):
    forbidden_hits = 0

    def _respond(self, status: int, payload: bytes = b"") -> None:
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        if payload:
            self.wfile.write(payload)
        self.close_connection = True

    def do_GET(self) -> None:  # noqa: N802 - stdlib handler API
        if self.path == "/image":
            payload = b"\xff\xd8\xff" + b"media"
            self._respond(200, payload)
            return
        if self.path == "/forbidden":
            type(self).forbidden_hits += 1
            self._respond(403)
            return
        self._respond(404)

    def log_message(self, format: str, *args: object) -> None:
        return


class ManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        _Handler.forbidden_hits = 0
        self.server = HTTPServer(("127.0.0.1", 0), _Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_loads_file_and_mux_items(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "manifest.json"
            path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "source": "https://reddit.com/user/example?tracking=1",
                        "items": [
                            {
                                "kind": "file",
                                "url": "https://i.redd.it/a.jpg?x=1",
                                "filename": "a.jpg",
                            },
                            {
                                "kind": "mux",
                                "video_url": "https://v.redd.it/id/video.mp4?x=1",
                                "audio_url": "https://v.redd.it/id/audio.mp4?x=1",
                                "filename": "b.mp4",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            document = load_manifest(path)
            self.assertEqual(len(document.items), 2)
            self.assertIn("?x=1", document.items[0].url or "")
            self.assertEqual(document.source, "https://reddit.com/user/example")

    def test_rejects_invalid_hash(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "manifest.json"
            path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "source": "https://reddit.com/user/example",
                        "items": [
                            {
                                "kind": "file",
                                "url": "https://i.redd.it/a.jpg",
                                "filename": "a.jpg",
                                "sha256": "bad",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(MediaPullerError):
                load_manifest(path)

    def test_rejects_duplicate_windows_filenames(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "manifest.json"
            path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "source": "https://reddit.com/user/example",
                        "items": [
                            {
                                "kind": "file",
                                "url": "https://i.redd.it/a.jpg",
                                "filename": "Media.jpg",
                            },
                            {
                                "kind": "file",
                                "url": "https://i.redd.it/b.jpg",
                                "filename": "media.JPG",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(MediaPullerError):
                load_manifest(path)

    def test_direct_download_is_atomic(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "image.jpg"
            result = download_url(
                f"http://127.0.0.1:{self.server.server_port}/image",
                destination,
                budget=ByteBudget(1024),
                timeout_seconds=5,
                allow_private=True,
            )
            self.assertEqual(result["status"], "downloaded")
            self.assertTrue(destination.exists())
            self.assertFalse((Path(temporary) / "image.jpg.part").exists())

    def test_403_is_not_retried(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(MediaPullerError) as raised:
                download_url(
                    f"http://127.0.0.1:{self.server.server_port}/forbidden",
                    Path(temporary) / "image.jpg",
                    budget=ByteBudget(None),
                    timeout_seconds=5,
                    retries=2,
                    allow_private=True,
                )
            self.assertEqual(raised.exception.code, ErrorCode.BLOCKED_403)
            self.assertEqual(_Handler.forbidden_hits, 1)

    def test_private_network_is_blocked_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(MediaPullerError) as raised:
                download_url(
                    f"http://127.0.0.1:{self.server.server_port}/image",
                    Path(temporary) / "image.jpg",
                    budget=ByteBudget(None),
                    timeout_seconds=5,
                )
            self.assertEqual(raised.exception.code, ErrorCode.INVALID_ARGUMENT)


if __name__ == "__main__":
    unittest.main()
