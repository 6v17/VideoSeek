"""Tests for the pid instance lock read/write/update/remove contract."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from src.app import instance_lock


class ApiBindTests(unittest.TestCase):
    def test_defaults(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(instance_lock.api_bind(), ("127.0.0.1", 8765))

    def test_env_override(self):
        with patch.dict(
            os.environ,
            {"VIDEOSEEK_AGENT_API_HOST": "0.0.0.0", "VIDEOSEEK_AGENT_API_PORT": "9999"},
        ):
            self.assertEqual(instance_lock.api_bind(), ("0.0.0.0", 9999))

    def test_invalid_port_falls_back(self):
        with patch.dict(os.environ, {"VIDEOSEEK_AGENT_API_PORT": "junk"}):
            self.assertEqual(instance_lock.api_bind()[1], 8765)


class ConfiguredApiEnabledTests(unittest.TestCase):
    def test_forced_off_wins(self):
        with patch.dict(os.environ, {"VIDEOSEEK_AGENT_API": "OFF"}):
            self.assertFalse(instance_lock.configured_api_enabled())

    def test_forced_on_wins(self):
        with patch.dict(os.environ, {"VIDEOSEEK_AGENT_API": "yes"}):
            self.assertTrue(instance_lock.configured_api_enabled())

    def test_reads_config_when_not_forced(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("src.app.config.load_config", return_value={"agent_api_enabled": True}),
        ):
            self.assertTrue(instance_lock.configured_api_enabled())

    def test_config_error_swallowed_to_false(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("src.app.config.load_config", side_effect=OSError("no config")),
        ):
            self.assertFalse(instance_lock.configured_api_enabled())


class LockRoundtripTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.path = os.path.join(self._temp.name, "agent_api.lock")
        self._path_patch = patch(
            "src.app.instance_lock.instance_lock_path",
            return_value=self.path,
        )
        self._path_patch.start()
        self.addCleanup(self._path_patch.stop)

    def test_write_then_read_roundtrip(self):
        with patch.dict(os.environ, {}, clear=True):
            instance_lock.write_instance_lock(api_enabled=True)
        with patch("src.app.instance_lock.pid_alive", return_value=True):
            lock = instance_lock.read_instance_lock()
        self.assertIsNotNone(lock)
        self.assertEqual(lock["pid"], os.getpid())
        self.assertEqual(lock["host"], "127.0.0.1")
        self.assertEqual(lock["port"], 8765)
        self.assertTrue(lock["api_enabled"])
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["pid"], os.getpid())

    def test_read_missing_file_returns_none(self):
        self.assertIsNone(instance_lock.read_instance_lock())

    def test_read_corrupt_json_returns_none(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.assertIsNone(instance_lock.read_instance_lock())

    def test_read_non_dict_payload_returns_none(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump([1, 2, 3], handle)
        self.assertIsNone(instance_lock.read_instance_lock())

    def test_read_invalid_pid_returns_none(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"pid": "junk", "host": "h", "port": 1}, handle)
        self.assertIsNone(instance_lock.read_instance_lock())

    def test_read_dead_pid_returns_none(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"pid": 424242, "host": "h", "port": 1}, handle)
        with patch("src.app.instance_lock.pid_alive", return_value=False):
            self.assertIsNone(instance_lock.read_instance_lock())

    def test_read_port_fallback_and_host_default(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "port": "junk"}, handle)
        with patch("src.app.instance_lock.pid_alive", return_value=True):
            lock = instance_lock.read_instance_lock()
        self.assertEqual(lock["port"], 8765)
        self.assertEqual(lock["host"], "127.0.0.1")
        self.assertFalse(lock["api_enabled"])

    def test_update_lock_ignores_foreign_owner(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"pid": 424242, "host": "h", "port": 1, "api_enabled": False}, handle)
        with patch("src.app.instance_lock.pid_alive", return_value=True):
            instance_lock.update_instance_lock(api_enabled=True)
        with open(self.path, encoding="utf-8") as handle:
            self.assertFalse(json.load(handle)["api_enabled"])

    def test_update_lock_rewrites_own_lock(self):
        instance_lock.write_instance_lock(api_enabled=False)
        instance_lock.update_instance_lock(api_enabled=True)
        with open(self.path, encoding="utf-8") as handle:
            self.assertTrue(json.load(handle)["api_enabled"])

    def test_update_lock_swallows_oserror(self):
        with patch(
            "src.app.instance_lock.write_instance_lock",
            side_effect=OSError("read-only"),
        ):
            instance_lock.update_instance_lock(api_enabled=True)

    def test_remove_lock_only_removes_own(self):
        instance_lock.write_instance_lock(api_enabled=True)
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"pid": 424242}, handle)
        instance_lock.remove_instance_lock()
        self.assertTrue(os.path.exists(self.path))

    def test_remove_lock_removes_own(self):
        instance_lock.write_instance_lock(api_enabled=True)
        instance_lock.remove_instance_lock()
        self.assertFalse(os.path.exists(self.path))

    def test_remove_missing_lock_is_noop(self):
        instance_lock.remove_instance_lock()


class PidAliveTests(unittest.TestCase):
    def test_nonpositive_pid_dead(self):
        self.assertFalse(instance_lock.pid_alive(0))
        self.assertFalse(instance_lock.pid_alive(-3))

    def test_own_pid_alive(self):
        self.assertTrue(instance_lock.pid_alive(os.getpid()))

    def test_posix_kill_error_means_dead(self):
        with (
            patch.object(sys, "platform", "linux"),
            patch("os.kill", side_effect=OSError("no such process")),
        ):
            self.assertFalse(instance_lock.pid_alive(424242))

    def test_posix_kill_success_means_alive(self):
        with (
            patch.object(sys, "platform", "linux"),
            patch("os.kill", return_value=None),
        ):
            self.assertTrue(instance_lock.pid_alive(424242))

    def _patch_win32(self, kernel32):
        windll = MagicMock()
        windll.kernel32 = kernel32
        return patch("ctypes.windll", windll, create=True)

    def test_windows_open_process_alive(self):
        kernel32 = MagicMock()
        kernel32.OpenProcess.return_value = 1234
        with (
            patch.object(sys, "platform", "win32"),
            self._patch_win32(kernel32),
        ):
            self.assertTrue(instance_lock.pid_alive(424242))
        kernel32.CloseHandle.assert_called_once_with(1234)

    def test_windows_access_denied_still_alive(self):
        kernel32 = MagicMock()
        kernel32.OpenProcess.return_value = None
        kernel32.GetLastError.return_value = 5
        with (
            patch.object(sys, "platform", "win32"),
            self._patch_win32(kernel32),
        ):
            self.assertTrue(instance_lock.pid_alive(424242))

    def test_windows_missing_process_dead(self):
        kernel32 = MagicMock()
        kernel32.OpenProcess.return_value = None
        kernel32.GetLastError.return_value = 87
        with (
            patch.object(sys, "platform", "win32"),
            self._patch_win32(kernel32),
        ):
            self.assertFalse(instance_lock.pid_alive(424242))


if __name__ == "__main__":
    unittest.main()
