"""Tests for the generated nginx videos conf (team mode)."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

from src.services.team_nginx_service import (
    _nginx_prefix_root,
    _nginx_quoted_path,
    write_videos_conf,
)


class NginxQuotedPathTests(unittest.TestCase):
    def test_backslashes_become_forward_slashes(self):
        self.assertEqual(_nginx_quoted_path("D:\\videos\\库 存"), '"D:/videos/库 存"')

    def test_quotes_escaped(self):
        self.assertEqual(_nginx_quoted_path('D:/a "b"'), '"D:/a \\"b\\""')

    def test_empty_path(self):
        self.assertEqual(_nginx_quoted_path(""), '""')


class NginxPrefixRootTests(unittest.TestCase):
    def test_appends_separator_when_missing(self):
        with patch("src.services.team_nginx_service.get_nginx_root", return_value="D:/nginx"):
            self.assertTrue(_nginx_prefix_root().endswith(os.sep))

    def test_keeps_existing_separator(self):
        with patch("src.services.team_nginx_service.get_nginx_root", return_value="D:/nginx/"):
            self.assertEqual(_nginx_prefix_root(), "D:/nginx/")


class WriteVideosConfTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.conf_path = os.path.join(self._temp.name, "videos.conf")
        patches = (
            patch(
                "src.services.team_nginx_service.get_nginx_conf_d_dir",
                return_value=self._temp.name,
            ),
            patch(
                "src.services.team_nginx_service.get_nginx_videos_conf_path",
                return_value=self.conf_path,
            ),
        )
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _read_conf(self) -> str:
        with open(self.conf_path, encoding="utf-8") as handle:
            return handle.read()

    def test_no_mounts_writes_503_block(self):
        with patch("src.services.team_nginx_service.build_media_mounts", return_value=[]):
            mounts = write_videos_conf(library_paths=[], listen_port=9000)
        conf = self._read_conf()
        self.assertEqual(mounts, [])
        self.assertIn("listen       9000;", conf)
        self.assertIn("location = /health", conf)
        self.assertIn('return 200 "ok', conf)
        self.assertIn("location /videos/", conf)
        self.assertIn('return 503 "no libraries mounted', conf)

    def test_mounts_write_alias_blocks(self):
        fake_mounts = [
            {
                "library_path": "D:/videos\\库 1",
                "url_prefix": "/v/lib0",
                "alias": "D:/videos\\库 1",
            }
        ]
        with patch(
            "src.services.team_nginx_service.build_media_mounts",
            return_value=fake_mounts,
        ) as build:
            mounts = write_videos_conf(library_paths=["D:/videos/库 1"], listen_port=8765)
        self.assertEqual(mounts, fake_mounts)
        build.assert_called_once_with(["D:/videos/库 1"])
        conf = self._read_conf()
        self.assertIn("listen       8765;", conf)
        # Comment keeps forward slashes; alias is quoted.
        self.assertIn("# D:/videos/库 1", conf)
        self.assertIn("location /v/lib0/ {", conf)
        self.assertIn('alias   "D:/videos/库 1";', conf)
        self.assertIn("add_header Accept-Ranges bytes;", conf)
        self.assertNotIn("503", conf)


if __name__ == "__main__":
    unittest.main()
