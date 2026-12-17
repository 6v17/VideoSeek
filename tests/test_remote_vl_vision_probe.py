import json
import unittest
from unittest.mock import MagicMock, patch

from src.core.understanding.components.remote_vl_caption import probe_remote_vl_vision


class RemoteVlVisionProbeTests(unittest.TestCase):
    def test_vision_probe_success(self):
        config = {
            "understanding": {
                "remote_vlm": {
                    "provider_mode": "cloud",
                    "provider_preset": "siliconflow",
                    "base_url": "https://api.siliconflow.cn/v1",
                    "model": "Qwen/Qwen2.5-VL-7B-Instruct",
                    "api_keys": {"siliconflow": "sk-test"},
                }
            }
        }
        fake_response = MagicMock()
        fake_response.read.return_value = json.dumps(
            {"choices": [{"message": {"content": "OK"}}]}
        ).encode("utf-8")
        fake_response.__enter__ = MagicMock(return_value=fake_response)
        fake_response.__exit__ = MagicMock(return_value=False)

        with patch("urllib.request.urlopen", return_value=fake_response):
            result = probe_remote_vl_vision(
                config["understanding"]["remote_vlm"],
                timeout_sec=10.0,
            )
        self.assertTrue(result.get("ok"))

    def test_vision_probe_rejects_reasoning_only_content(self):
        settings = {
            "provider_mode": "cloud",
            "provider_preset": "openai",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-reasoner-vl",
            "api_keys": {"openai": "sk-test"},
        }
        fake_response = MagicMock()
        fake_response.read.return_value = json.dumps(
            {
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {"content": "", "reasoning_content": "我们需要回答 JSON。需要分析抽帧……"},
                    }
                ]
            }
        ).encode("utf-8")
        fake_response.__enter__ = MagicMock(return_value=fake_response)
        fake_response.__exit__ = MagicMock(return_value=False)

        with patch("urllib.request.urlopen", return_value=fake_response):
            result = probe_remote_vl_vision(settings, timeout_sec=10.0)
        self.assertFalse(result.get("ok"))
        self.assertIn("reasoning only", result.get("error", ""))
        self.assertIn("length", result.get("error", ""))


if __name__ == "__main__":
    unittest.main()
