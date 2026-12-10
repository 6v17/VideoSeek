"""Tests for download_file streaming, progress, and failure cleanup."""

from __future__ import annotations

import hashlib
import io
import os
import tempfile
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from src.services.download_utils import download_file, safe_int

_PAYLOAD = b"videoseek-bytes" * 1024  # ~15 KiB, forces several 256 KiB read chunks? No: single read.


class FakeResponse:
    def __init__(self, body: bytes, content_length=""):
        self._stream = io.BytesIO(body)
        self.headers = {"Content-Length": content_length}
        self.total = len(body)

    def read(self, size: int) -> bytes:
        return self._stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class SafeIntTests(unittest.TestCase):
    def test_parses_strings(self):
        self.assertEqual(safe_int("42"), 42)
        self.assertEqual(safe_int(7), 7)

    def test_garbage_is_zero(self):
        self.assertEqual(safe_int(None), 0)
        self.assertEqual(safe_int("junk"), 0)


class DownloadFileTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.target = os.path.join(self._temp.name, "out.bin")
        self.digest = hashlib.sha256(_PAYLOAD).hexdigest()

    def _meta_patch(self):
        return patch(
            "src.services.download_utils.get_app_meta",
            return_value={"remote_timeout": 4},
        )

    def test_download_writes_file_and_reports_progress(self):
        response = FakeResponse(_PAYLOAD, content_length=str(len(_PAYLOAD)))
        progress = MagicMock()
        with (
            patch("urllib.request.urlopen", return_value=response) as urlopen,
            self._meta_patch(),
        ):
            download_file(
                "https://example.com/f.bin",
                self.target,
                progress_callback=progress,
                source_label="f.bin",
            )
        with open(self.target, "rb") as handle:
            self.assertEqual(handle.read(), _PAYLOAD)
        progress.assert_called_once()
        args = progress.call_args.args
        self.assertEqual(args[0], len(_PAYLOAD))
        self.assertEqual(args[1], len(_PAYLOAD))
        self.assertEqual(args[2], "f.bin")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.headers.get("User-agent"), "VideoSeek/download")

    def test_matching_checksum_passes(self):
        response = FakeResponse(_PAYLOAD)
        with patch("urllib.request.urlopen", return_value=response), self._meta_patch():
            download_file(
                "https://example.com/f.bin",
                self.target,
                expected_sha256=self.digest.upper(),
            )
        self.assertTrue(os.path.exists(self.target))

    def test_checksum_mismatch_removes_file_and_raises(self):
        response = FakeResponse(_PAYLOAD)
        with (
            patch("urllib.request.urlopen", return_value=response),
            self._meta_patch(),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                download_file(
                    "https://example.com/f.bin",
                    self.target,
                    expected_sha256="0" * 64,
                )
        self.assertIn("Checksum mismatch", str(ctx.exception))
        self.assertFalse(os.path.exists(self.target))

    def test_url_error_removes_partial_file_and_raises(self):
        class _FailingResponse(FakeResponse):
            def read(self, size: int) -> bytes:
                chunk = self._stream.read(size)
                if chunk:
                    return chunk
                raise urllib.error.URLError("conn reset")

        with (
            patch("urllib.request.urlopen", return_value=_FailingResponse(_PAYLOAD)),
            self._meta_patch(),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                download_file("https://example.com/f.bin", self.target)
        self.assertIn("Failed to download", str(ctx.exception))
        self.assertFalse(os.path.exists(self.target))


if __name__ == "__main__":
    unittest.main()
