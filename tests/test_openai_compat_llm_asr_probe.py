import json
import unittest
from unittest.mock import MagicMock, patch

from src.services.asr_settings import probe_remote_asr_draft
from src.services.llm_settings import probe_remote_llm_draft


class OpenAiCompatLlmAsrProbeTests(unittest.TestCase):
    def test_llm_draft_cloud_unlisted_chat_ok(self):
        catalog_body = json.dumps({"data": [{"id": "other-model"}]}).encode("utf-8")
        draft = {
            "provider_mode": "cloud",
            "provider_preset": "siliconflow",
            "base_url": "https://api.siliconflow.cn/v1",
            "model": "deepseek-ai/DeepSeek-V3",
            "api_keys": {"siliconflow": "sk-test"},
        }

        with (
            patch(
                "src.services.cancellable_http.urlopen_read_with_deadline",
                return_value=(200, catalog_body),
            ),
            patch(
                "src.services.cancellable_http.urlopen_json_with_stop",
                return_value={"choices": [{"message": {"content": "OK"}}]},
            ),
        ):
            probe = probe_remote_llm_draft(draft, timeout_sec=20.0, chat_probe=True)

        self.assertTrue(probe.get("reachable"))
        self.assertTrue(probe.get("model_available"))
        self.assertTrue(probe.get("chat_probed"))
        self.assertTrue(probe.get("model_unlisted"))

    def test_asr_draft_cloud_unlisted_speech_ok(self):
        catalog_body = json.dumps({"data": [{"id": "other-asr"}]}).encode("utf-8")
        draft = {
            "provider_mode": "cloud",
            "provider_preset": "siliconflow",
            "base_url": "https://api.siliconflow.cn/v1",
            "model": "FunAudioLLM/SenseVoiceSmall",
            "api_keys": {"siliconflow": "sk-test"},
        }

        with (
            patch(
                "src.services.cancellable_http.urlopen_read_with_deadline",
                return_value=(200, catalog_body),
            ),
            patch(
                "src.core.asr.transcribe_remote.probe_remote_asr_transcription",
                return_value={"ok": True, "detail": "silent clip accepted"},
            ),
        ):
            probe = probe_remote_asr_draft(draft, timeout_sec=25.0, asr_probe=True)

        self.assertTrue(probe.get("reachable"))
        self.assertTrue(probe.get("model_available"))
        self.assertTrue(probe.get("asr_probed"))
        self.assertTrue(probe.get("model_unlisted"))

    def test_llm_local_catalog_miss_without_chat_probe(self):
        catalog_body = json.dumps({"data": [{"id": "local-other"}]}).encode("utf-8")
        draft = {
            "provider_mode": "local",
            "provider_preset": "lm_studio",
            "base_url": "http://127.0.0.1:1234/v1",
            "model": "missing-model",
            "api_keys": {},
        }

        with patch("src.services.openai_compat_probe.urllib.request.urlopen") as urlopen:
            response = urlopen.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = catalog_body
            probe = probe_remote_llm_draft(draft, timeout_sec=20.0, chat_probe=False)

        self.assertEqual(probe.get("error_code"), "model_not_found")
        self.assertFalse(probe.get("model_available"))

    def test_probe_chat_wraps_connection_closed(self):
        import http.client

        from src.services.openai_compat_probe import probe_minimal_text_chat

        with patch(
            "urllib.request.urlopen",
            side_effect=http.client.RemoteDisconnected("Remote end closed connection without response"),
        ):
            result = probe_minimal_text_chat(
                base_url="http://127.0.0.1:9/v1",
                headers={},
                model="m",
                timeout_sec=5.0,
            )
        self.assertFalse(result.get("ok"))
        self.assertIn("Remote end closed", result.get("error", ""))

    def test_probe_chat_ignores_reasoning_content_as_answer(self):
        from src.services.openai_compat_probe import probe_minimal_text_chat

        resp = MagicMock()
        resp.read.return_value = json.dumps(
            {"choices": [{"message": {"content": "", "reasoning_content": "thinking..."}}]}
        ).encode("utf-8")
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__ = MagicMock(return_value=False)
        with patch("urllib.request.urlopen", return_value=resp):
            result = probe_minimal_text_chat(
                base_url="http://127.0.0.1:9/v1",
                headers={},
                model="m",
                timeout_sec=5.0,
            )
        self.assertFalse(result.get("ok"))
        self.assertIn("empty", result.get("error", ""))

    def test_fetch_models_catalog_wraps_connection_closed(self):
        import http.client

        from src.services.openai_compat_probe import fetch_models_catalog

        with patch(
            "urllib.request.urlopen",
            side_effect=http.client.RemoteDisconnected("Remote end closed connection without response"),
        ):
            result = fetch_models_catalog(
                base_url="http://127.0.0.1:9/v1", headers={}, timeout_sec=5.0, light=False
            )
        self.assertFalse(result.get("reachable"))
        self.assertEqual(result.get("error_code"), "unreachable")

        with patch(
            "src.services.cancellable_http.urlopen_read_with_deadline",
            side_effect=http.client.RemoteDisconnected("Remote end closed connection without response"),
        ):
            result = fetch_models_catalog(
                base_url="http://127.0.0.1:9/v1", headers={}, timeout_sec=5.0, light=True
            )
        self.assertFalse(result.get("reachable"))
        self.assertEqual(result.get("error_code"), "unreachable")


if __name__ == "__main__":
    unittest.main()
