import json
import unittest
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

from src.core.understanding.base import UnderstandingStoppedError
from src.core.understanding.components.remote_vl_caption import (
    RemoteVlCaptionComponent,
    limit_image_long_edge,
    resolve_vlm_upload_limits,
)


REMOTE_MANIFEST = {
    "kind": "understanding_component",
    "manifest_version": 1,
    "id": "vision/image_caption/qwen3-vl-remote",
    "modality": "vision",
    "task": "image_caption",
    "model_id": "qwen3-vl-remote",
    "delivery": "remote",
    "engine": {"registry_key": "vision.image_caption.qwen3_vl_remote"},
    "required_files": ["understanding_manifest.json"],
}


class RemoteVlCaptionTests(unittest.TestCase):
    def test_limit_image_long_edge_scales_wide_composite(self):
        image = np.zeros((1080, 3840, 3), dtype=np.uint8)
        scaled = limit_image_long_edge(image, 1280)
        self.assertEqual(max(scaled.shape[0], scaled.shape[1]), 1280)
        self.assertLess(scaled.shape[1], image.shape[1])

    def test_resolve_vlm_upload_limits_cloud_defaults(self):
        edge, quality = resolve_vlm_upload_limits(
            {"provider_mode": "cloud"},
            {"jpeg_quality": 85},
        )
        self.assertEqual(edge, 1280)
        self.assertEqual(quality, 80)

    def test_infer_cloud_upload_scales_before_jpeg(self):
        image = np.zeros((1080, 3840, 3), dtype=np.uint8)
        response_body = {
            "choices": [{"message": {"content": "ok"}}],
        }
        fake_response = MagicMock()
        fake_response.read.return_value = json.dumps(response_body).encode("utf-8")
        fake_response.__enter__ = MagicMock(return_value=fake_response)
        fake_response.__exit__ = MagicMock(return_value=False)
        config = {
            "understanding": {
                "remote_vlm": {
                    "provider_mode": "cloud",
                    "provider_preset": "dashscope",
                    "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                    "model": "qwen3-vl-plus",
                    "api_keys": {"dashscope": "sk-test"},
                    "timeout_sec": 30,
                }
            }
        }
        component = RemoteVlCaptionComponent(REMOTE_MANIFEST, "/tmp/qwen3-vl-remote", config=config)
        encoded_sizes: list[tuple[int, int]] = []

        def _capture_encode(img, *, jpeg_quality):
            encoded_sizes.append((int(img.shape[1]), int(img.shape[0])))
            ok, encoded = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), int(jpeg_quality)])
            self.assertTrue(ok)
            return __import__("base64").b64encode(encoded.tobytes()).decode("ascii")

        with patch("urllib.request.urlopen", return_value=fake_response):
            with patch(
                "src.core.understanding.components.remote_vl_caption._encode_image_jpeg_base64",
                side_effect=_capture_encode,
            ):
                component.infer(image)
        self.assertEqual(len(encoded_sizes), 1)
        self.assertEqual(max(encoded_sizes[0]), 1280)

    def test_infer_returns_caption_text(self):
        image = np.zeros((64, 64, 3), dtype=np.uint8)
        cv2.rectangle(image, (10, 10), (50, 50), (255, 255, 255), -1)
        response_body = {
            "choices": [{"message": {"content": "a white square on black background"}}],
        }
        fake_response = MagicMock()
        fake_response.read.return_value = json.dumps(response_body).encode("utf-8")
        fake_response.__enter__ = MagicMock(return_value=fake_response)
        fake_response.__exit__ = MagicMock(return_value=False)

        config = {
            "understanding": {
                "remote_vlm": {
                    "base_url": "http://127.0.0.1:1234/v1",
                    "model": "qwen3-vl-8b-instruct",
                    "prompt": "Describe the image.",
                    "timeout_sec": 30,
                    "max_tokens": 64,
                }
            }
        }
        component = RemoteVlCaptionComponent(REMOTE_MANIFEST, "/tmp/qwen3-vl-remote", config=config)
        with patch("urllib.request.urlopen", return_value=fake_response) as mock_urlopen:
            result = component.infer(image)

        self.assertEqual(result["text"], "a white square on black background")
        mock_urlopen.assert_called_once()
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:1234/v1/chat/completions")
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["model"], "qwen3-vl-8b-instruct")
        self.assertTrue(payload["messages"][0]["content"][0]["text"])
        self.assertNotIn("Authorization", request.headers)

    def test_infer_sends_authorization_when_api_key_configured(self):
        image = np.zeros((64, 64, 3), dtype=np.uint8)
        response_body = {
            "choices": [{"message": {"content": "caption"}}],
        }
        fake_response = MagicMock()
        fake_response.read.return_value = json.dumps(response_body).encode("utf-8")
        fake_response.__enter__ = MagicMock(return_value=fake_response)
        fake_response.__exit__ = MagicMock(return_value=False)

        config = {
            "understanding": {
                "remote_vlm": {
                    "provider_mode": "cloud",
                    "provider_preset": "openai",
                    "base_url": "https://api.openai.com/v1",
                    "model": "gpt-4o",
                    "api_keys": {"openai": "sk-test-key"},
                    "prompt": "Describe the image.",
                    "timeout_sec": 30,
                    "max_tokens": 64,
                }
            }
        }
        component = RemoteVlCaptionComponent(REMOTE_MANIFEST, "/tmp/qwen3-vl-remote", config=config)
        with patch("urllib.request.urlopen", return_value=fake_response) as mock_urlopen:
            component.infer(image)

        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer sk-test-key")

    def _fake_http(self, body: dict):
        resp = MagicMock()
        resp.read.return_value = json.dumps(body).encode("utf-8")
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__ = MagicMock(return_value=False)
        return resp

    def test_infer_never_falls_back_to_reasoning_content(self):
        from src.core.understanding.components.remote_vl_caption import call_remote_vlm_text_completion

        image = np.zeros((32, 32, 3), dtype=np.uint8)
        config = {
            "understanding": {
                "remote_vlm": {
                    "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-reasoner-vl",
                    "max_tokens": 192,
                }
            }
        }
        body = {
            "choices": [
                {
                    "finish_reason": "length",
                    "message": {"content": "", "reasoning_content": "左帧13.6 右17.4，画面是沙漠……"},
                }
            ]
        }
        component = RemoteVlCaptionComponent(REMOTE_MANIFEST, "/tmp/qwen3-vl-remote", config=config)
        with patch("urllib.request.urlopen", return_value=self._fake_http(body)):
            with self.assertRaises(RuntimeError) as ctx:
                component.infer(image)
            self.assertIn("reasoning only", str(ctx.exception))
            with self.assertRaises(RuntimeError):
                call_remote_vlm_text_completion(prompt="写大纲", config=config)

    def test_payload_options_thinking_budget_and_json_mode(self):
        image = np.zeros((32, 32, 3), dtype=np.uint8)
        body = {"choices": [{"message": {"content": '{"visible":"a"}'}}]}
        for model, expected_key in (("qwen3-vl-plus", "enable_thinking"), ("deepseek-vl", "thinking")):
            config = {
                "understanding": {
                    "remote_vlm": {
                        "provider_preset": "dashscope",
                        "base_url": "https://example.com/v1",
                        "model": model,
                        "max_tokens": 2048,
                        "disable_thinking": True,
                        "response_format_json": True,
                    }
                }
            }
            component = RemoteVlCaptionComponent(REMOTE_MANIFEST, "/tmp/qwen3-vl-remote", config=config)
            with patch("urllib.request.urlopen", return_value=self._fake_http(body)) as mock_open:
                component.infer(image)
            payload = json.loads(mock_open.call_args.args[0].data.decode("utf-8"))
            self.assertEqual(payload["max_tokens"], 2048)
            self.assertEqual(payload["response_format"], {"type": "json_object"})
            if expected_key == "enable_thinking":
                self.assertIs(payload["enable_thinking"], False)
            else:
                self.assertEqual(payload["thinking"], {"type": "disabled"})

    def test_thinking_models_disable_thinking_by_name_without_setting(self):
        image = np.zeros((32, 32, 3), dtype=np.uint8)
        body = {"choices": [{"message": {"content": '{"visible":"a"}'}}]}
        for model, expected_key in (
            ("deepseek-v4-flash", "thinking"),
            ("qwen3-vl-thinking", "enable_thinking"),
        ):
            config = {
                "understanding": {
                    "remote_vlm": {
                        "provider_preset": "dashscope",
                        "base_url": "https://example.com/v1",
                        "model": model,
                    }
                }
            }
            component = RemoteVlCaptionComponent(REMOTE_MANIFEST, "/tmp/qwen3-vl-remote", config=config)
            with patch("urllib.request.urlopen", return_value=self._fake_http(body)) as mock_open:
                component.infer(image)
            payload = json.loads(mock_open.call_args.args[0].data.decode("utf-8"))
            if expected_key == "thinking":
                self.assertEqual(payload.get("thinking"), {"type": "disabled"}, model)
            else:
                self.assertIs(payload.get("enable_thinking"), False, model)

    def test_plain_model_name_does_not_get_thinking_flags(self):
        image = np.zeros((32, 32, 3), dtype=np.uint8)
        body = {"choices": [{"message": {"content": "a plain description"}}]}
        config = {
            "understanding": {
                "remote_vlm": {
                    "provider_preset": "openai",
                    "base_url": "https://example.com/v1",
                    "model": "gpt-4o",
                }
            }
        }
        component = RemoteVlCaptionComponent(REMOTE_MANIFEST, "/tmp/qwen3-vl-remote", config=config)
        with patch("urllib.request.urlopen", return_value=self._fake_http(body)) as mock_open:
            component.infer(image)
        payload = json.loads(mock_open.call_args.args[0].data.decode("utf-8"))
        self.assertNotIn("thinking", payload)
        self.assertNotIn("enable_thinking", payload)

    def test_infer_wraps_remote_disconnect_as_runtime_error(self):
        import http.client

        image = np.zeros((32, 32, 3), dtype=np.uint8)
        config = {
            "understanding": {
                "remote_vlm": {
                    "provider_preset": "dashscope",
                    "base_url": "https://example.com/v1",
                    "model": "qwen3-vl-plus",
                }
            }
        }
        component = RemoteVlCaptionComponent(REMOTE_MANIFEST, "/tmp/qwen3-vl-remote", config=config)
        with patch(
            "urllib.request.urlopen",
            side_effect=http.client.RemoteDisconnected("Remote end closed connection without response"),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                component.infer(image)
        self.assertIn("connection failed", str(ctx.exception))

    def test_infer_empty_image_returns_empty_text(self):
        component = RemoteVlCaptionComponent(REMOTE_MANIFEST, "/tmp/qwen3-vl-remote")
        self.assertEqual(component.infer(None)["text"], "")

    def test_infer_raises_when_stop_requested_before_request(self):
        component = RemoteVlCaptionComponent(REMOTE_MANIFEST, "/tmp/qwen3-vl-remote")
        component.bind_should_stop_callback(lambda: True)
        image = np.zeros((8, 8, 3), dtype=np.uint8)
        with self.assertRaises(UnderstandingStoppedError):
            component.infer(image)

    def test_infer_stop_during_inflight_does_not_wait_for_timeout(self):
        import threading
        import time

        image = np.zeros((8, 8, 3), dtype=np.uint8)
        release = threading.Event()
        stop = {"flag": False}
        entered = threading.Event()

        class _BlockingResponse:
            def read(self):
                entered.set()
                release.wait(timeout=30)
                return json.dumps({"choices": [{"message": {"content": "late"}}]}).encode("utf-8")

            def close(self):
                release.set()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        config = {
            "understanding": {
                "remote_vlm": {
                    "base_url": "http://127.0.0.1:1234/v1",
                    "model": "qwen3-vl-8b-instruct",
                    "timeout_sec": 30,
                    "max_tokens": 64,
                }
            }
        }
        component = RemoteVlCaptionComponent(REMOTE_MANIFEST, "/tmp/qwen3-vl-remote", config=config)
        component.bind_should_stop_callback(lambda: stop["flag"])
        started = time.monotonic()
        with patch("urllib.request.urlopen", return_value=_BlockingResponse()):
            def _arm_stop():
                self.assertTrue(entered.wait(timeout=2.0))
                stop["flag"] = True

            arm = threading.Thread(target=_arm_stop, daemon=True)
            arm.start()
            with self.assertRaises(UnderstandingStoppedError):
                component.infer(image)
            arm.join(timeout=2.0)
        self.assertLess(time.monotonic() - started, 5.0)
