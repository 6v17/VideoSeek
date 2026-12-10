import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from src.core.asr.audio_extract import (
    _run_ffmpeg,
    encode_asr_upload_bytes,
    extract_audio_mono_f32,
    extract_audio_wav,
)


class AudioExtractTests(unittest.TestCase):
    def test_run_ffmpeg_maps_timeout_to_runtime_error(self):
        with patch(
            "src.core.asr.audio_extract.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd=["ffmpeg"], timeout=1.0),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                _run_ffmpeg(["ffmpeg", "-version"], timeout_sec=1.0)
        self.assertIn("timed out", str(ctx.exception).lower())


class ExtractAudioMonoTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.media = os.path.join(self._temp.name, "clip.mp4")
        with open(self.media, "wb") as handle:
            handle.write(b"fake media")

    def test_missing_media_raises_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            extract_audio_mono_f32(os.path.join(self._temp.name, "nope.mp4"))

    def test_ffmpeg_unavailable_raises_runtime_error(self):
        with patch("src.core.asr.audio_extract.has_ffmpeg", return_value=False):
            with self.assertRaises(RuntimeError) as ctx:
                extract_audio_mono_f32(self.media)
        self.assertIn("ffmpeg", str(ctx.exception).lower())

    def test_nonpositive_sample_rate_raises_value_error(self):
        with patch("src.core.asr.audio_extract.has_ffmpeg", return_value=True):
            with self.assertRaises(ValueError):
                extract_audio_mono_f32(self.media, sample_rate=0)

    def _fake_ffmpeg_success(self, pcm_bytes: bytes):
        def _runner(cmd, **kwargs):
            with open(cmd[-1], "wb") as handle:
                handle.write(pcm_bytes)
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        return _runner

    def test_success_converts_pcm_to_float32_and_cleans_temp(self):
        pcm = np.array([0, 16384, -16384, 32767, -32768], dtype=np.int16).tobytes()
        progress = []
        with (
            patch("src.core.asr.audio_extract.has_ffmpeg", return_value=True),
            patch("src.core.asr.audio_extract.get_ffmpeg_path", return_value="ffmpeg"),
            patch(
                "src.core.asr.audio_extract.subprocess.run",
                side_effect=self._fake_ffmpeg_success(pcm),
            ),
        ):
            samples = extract_audio_mono_f32(
                self.media,
                sample_rate=16000,
                progress_callback=lambda frac, stage: progress.append((frac, stage)),
            )
        self.assertEqual(samples.dtype, np.float32)
        np.testing.assert_allclose(samples[:3], [0.0, 0.5, -0.5], atol=1e-6)
        self.assertEqual(progress, [(0.0, "extract_audio"), (1.0, "extract_audio")])
        leftovers = [name for name in os.listdir(self._temp.name) if name.startswith("videoseek_pcm_")]
        self.assertEqual(leftovers, [])

    def test_ffmpeg_failure_raises_and_cleans_temp(self):
        def _runner(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 1, b"", b"some error")

        with (
            patch("src.core.asr.audio_extract.has_ffmpeg", return_value=True),
            patch("src.core.asr.audio_extract.get_ffmpeg_path", return_value="ffmpeg"),
            patch("src.core.asr.audio_extract.subprocess.run", side_effect=_runner),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                extract_audio_mono_f32(self.media)
        self.assertIn("some error", str(ctx.exception))
        leftovers = [name for name in os.listdir(self._temp.name) if name.startswith("videoseek_pcm_")]
        self.assertEqual(leftovers, [])


class ExtractAudioWavTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.media = os.path.join(self._temp.name, "clip.mp4")
        with open(self.media, "wb") as handle:
            handle.write(b"fake media")

    def _patches(self, wav_bytes=b"RIFFfake-wav"):
        def _runner(cmd, **kwargs):
            with open(cmd[-1], "wb") as handle:
                handle.write(wav_bytes)
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        return (
            patch("src.core.asr.audio_extract.has_ffmpeg", return_value=True),
            patch("src.core.asr.audio_extract.get_ffmpeg_path", return_value="ffmpeg"),
            patch("src.core.asr.audio_extract.subprocess.run", side_effect=_runner),
        )

    def test_success_writes_wav_and_returns_path(self):
        dest = os.path.join(self._temp.name, "out.wav")
        p_ffmpeg, p_path, p_run = self._patches()
        with p_ffmpeg, p_path, p_run:
            result = extract_audio_wav(self.media, dest, sample_rate=16000)
        self.assertEqual(result, dest)
        with open(dest, "rb") as handle:
            self.assertEqual(handle.read(), b"RIFFfake-wav")

    def test_ffmpeg_failure_removes_dest_and_raises(self):
        def _runner(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 2, b"", b"boom")

        dest = os.path.join(self._temp.name, "out.wav")
        with (
            patch("src.core.asr.audio_extract.has_ffmpeg", return_value=True),
            patch("src.core.asr.audio_extract.get_ffmpeg_path", return_value="ffmpeg"),
            patch("src.core.asr.audio_extract.subprocess.run", side_effect=_runner),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                extract_audio_wav(self.media, dest)
        self.assertIn("boom", str(ctx.exception))
        self.assertFalse(os.path.exists(dest))

    def test_missing_media_raises(self):
        with self.assertRaises(FileNotFoundError):
            extract_audio_wav(os.path.join(self._temp.name, "nope.mp4"))


class EncodeAsrUploadBytesTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.wav = os.path.join(self._temp.name, "clip.wav")
        with open(self.wav, "wb") as handle:
            handle.write(b"fake-wav-bytes")

    def test_missing_wav_raises(self):
        with self.assertRaises(FileNotFoundError):
            encode_asr_upload_bytes(os.path.join(self._temp.name, "nope.wav"))

    def test_no_ffmpeg_falls_back_to_wav(self):
        with patch("src.core.asr.audio_extract.has_ffmpeg", return_value=False):
            payload, name, mime = encode_asr_upload_bytes(self.wav)
        self.assertEqual(payload, b"fake-wav-bytes")
        self.assertEqual(name, "clip.wav")
        self.assertEqual(mime, "audio/wav")

    def test_mp3_success_prefers_compact_payload(self):
        mp3_bytes = b"ID3fake-mp3"

        def _runner(cmd, **kwargs):
            with open(cmd[-1], "wb") as handle:
                handle.write(mp3_bytes)
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        with (
            patch("src.core.asr.audio_extract.has_ffmpeg", return_value=True),
            patch("src.core.asr.audio_extract.get_ffmpeg_path", return_value="ffmpeg"),
            patch("src.core.asr.audio_extract.subprocess.run", side_effect=_runner),
        ):
            payload, name, mime = encode_asr_upload_bytes(self.wav, sample_rate=16000)
        self.assertEqual(payload, mp3_bytes)
        self.assertEqual(name, "clip.mp3")
        self.assertEqual(mime, "audio/mpeg")
        self.assertFalse(os.path.exists(os.path.join(self._temp.name, "clip.mp3")))

    def test_mp3_failure_falls_back_to_wav(self):
        def _runner(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 1, b"", b"lame missing")

        with (
            patch("src.core.asr.audio_extract.has_ffmpeg", return_value=True),
            patch("src.core.asr.audio_extract.get_ffmpeg_path", return_value="ffmpeg"),
            patch("src.core.asr.audio_extract.subprocess.run", side_effect=_runner),
        ):
            payload, name, mime = encode_asr_upload_bytes(self.wav)
        self.assertEqual(payload, b"fake-wav-bytes")
        self.assertEqual(name, "clip.wav")
        self.assertEqual(mime, "audio/wav")


if __name__ == "__main__":
    unittest.main()
