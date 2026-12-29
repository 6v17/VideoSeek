import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from src.app.config import DEFAULT_UNDERSTANDING_CONFIG
from src.services import understanding_import_service, understanding_resource_service


LOCAL_COMPONENT_MANIFEST = {
    "kind": "understanding_component",
    "manifest_version": 1,
    "id": "vision/image_caption/local-dummy",
    "modality": "vision",
    "task": "image_caption",
    "model_id": "local-dummy",
    "display_name": "Local Dummy Caption (ONNX)",
    "install_relpath": "components/vision/image_caption/local-dummy",
    "input_kind": "chunk_keyframe",
    "output_kind": "caption",
    "engine": {"registry_key": "vision.image_caption.qwen3_vl_remote"},
    "required_files": ["weights.onnx"],
    "files": {"model": "weights.onnx"},
}

CAPTION_MANIFEST = {
    "kind": "understanding_component",
    "manifest_version": 1,
    "id": "vision/image_caption/qwen3-vl-remote",
    "modality": "vision",
    "task": "image_caption",
    "model_id": "qwen3-vl-remote",
    "display_name": "External VLM Caption",
    "delivery": "remote",
    "install_relpath": "components/vision/image_caption/qwen3-vl-remote",
    "input_kind": "chunk_keyframe",
    "output_kind": "caption",
    "engine": {"registry_key": "vision.image_caption.qwen3_vl_remote"},
    "required_files": ["understanding_manifest.json"],
}

VISION_BASELINE_PROFILE_MANIFEST = {
    "kind": "understanding_profile",
    "manifest_version": 1,
    "id": "vision_baseline_v1",
    "display_name": "视觉基础版",
    "package_version": "1.0.0",
    "install_relpath": "profiles/vision_baseline_v1",
    "requires": {
        "components": [
            "vision/image_caption/qwen3-vl-remote",
        ],
        "optional_components": [],
    },
    "pipeline": [
        {
            "step": "image_caption",
            "component": "vision/image_caption/qwen3-vl-remote",
            "enabled": True,
        },
    ],
    "defaults": {
        "keyframe_strategy": "midpoint",
    },
}


def _write_component_zip(zip_path: Path, manifest: dict, payload_name: str) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("understanding_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        archive.writestr(payload_name, b"dummy-model")


class UnderstandingImportServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.model_root = Path(self.temp_dir.name) / "models"
        self.model_root.mkdir(parents=True)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_import_single_component_zip(self):
        zip_path = self.model_root / "vision-image-caption-local-dummy.zip"
        _write_component_zip(zip_path, LOCAL_COMPONENT_MANIFEST, "weights.onnx")

        result = understanding_import_service.import_understanding_component_zip(str(self.model_root), str(zip_path))

        self.assertEqual(result["component_id"], "vision/image_caption/local-dummy")
        install_dir = Path(result["install_dir"])
        self.assertTrue((install_dir / "understanding_manifest.json").is_file())
        self.assertTrue((install_dir / "weights.onnx").is_file())
        self.assertTrue(result["imported"])
        self.assertFalse(result["updated"])

    def test_import_two_component_zips(self):
        local_zip = self.model_root / "vision-image-caption-local-dummy.zip"
        _write_component_zip(local_zip, LOCAL_COMPONENT_MANIFEST, "weights.onnx")

        result = understanding_import_service.import_understanding_component_zips(
            str(self.model_root),
            [str(local_zip)],
        )

        self.assertEqual(result["imported"], ["vision/image_caption/local-dummy"])
        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["components"]), 1)

    def test_import_rejects_invalid_kind(self):
        zip_path = self.model_root / "invalid.zip"
        invalid_manifest = dict(LOCAL_COMPONENT_MANIFEST)
        invalid_manifest["kind"] = "model_profile"
        _write_component_zip(zip_path, invalid_manifest, "weights.onnx")

        with self.assertRaises(RuntimeError):
            understanding_import_service.import_understanding_component_zip(str(self.model_root), str(zip_path))

    def test_import_rejects_nested_manifest(self):
        zip_path = self.model_root / "nested.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("understanding_manifest.json", json.dumps(LOCAL_COMPONENT_MANIFEST))
            archive.writestr("nested/understanding_manifest.json", json.dumps(LOCAL_COMPONENT_MANIFEST))
            archive.writestr("weights.onnx", b"dummy-model")

        with self.assertRaises(RuntimeError):
            understanding_import_service.import_understanding_component_zip(str(self.model_root), str(zip_path))

    def test_import_continue_on_error(self):
        good_zip = self.model_root / "good.zip"
        bad_zip = self.model_root / "bad.zip"
        _write_component_zip(good_zip, LOCAL_COMPONENT_MANIFEST, "weights.onnx")
        _write_component_zip(bad_zip, {"kind": "understanding_component"}, "weights.onnx")

        result = understanding_import_service.import_understanding_component_zips(
            str(self.model_root),
            [str(bad_zip), str(good_zip)],
            continue_on_error=True,
        )

        self.assertEqual(result["imported"], ["vision/image_caption/local-dummy"])
        self.assertEqual(len(result["errors"]), 1)

    def test_import_verifies_checksum(self):
        zip_path = self.model_root / "vision-image-caption-local-dummy.zip"
        _write_component_zip(zip_path, LOCAL_COMPONENT_MANIFEST, "weights.onnx")
        digest = understanding_import_service._sha256_file(str(zip_path))
        sha_path = self.model_root / "vision-image-caption-local-dummy.zip.sha256"
        sha_path.write_text(f"{digest}  {zip_path.name}\n", encoding="utf-8")

        result = understanding_import_service.import_understanding_component_zip(
            str(self.model_root),
            str(zip_path),
            sha256_file=str(sha_path),
        )

        self.assertTrue(result["checksum_verified"])


    def test_classify_package_zip(self):
        local_zip = self.model_root / "local-dummy.zip"
        _write_component_zip(local_zip, LOCAL_COMPONENT_MANIFEST, "weights.onnx")
        self.assertEqual(understanding_import_service.classify_package_zip(str(local_zip)), "understanding")

        search_zip = self.model_root / "clip.zip"
        with zipfile.ZipFile(search_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("openai-clip/vit-base-patch32/model_manifest.json", "{}")
            archive.writestr("openai-clip/vit-base-patch32/clip_visual.onnx", b"x")
        self.assertEqual(understanding_import_service.classify_package_zip(str(search_zip)), "search")


class UnderstandingResourceServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.model_root = self.root / "models"
        self.model_root.mkdir(parents=True)
        self.builtin_profiles = self.root / "resources" / "understanding_profiles" / "vision_baseline_v1"
        self.builtin_profiles.mkdir(parents=True)
        (self.builtin_profiles / "profile_manifest.json").write_text(
            json.dumps(VISION_BASELINE_PROFILE_MANIFEST, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _install_component(self, manifest: dict, payload_name: str | None = None) -> None:
        install_relpath = manifest["install_relpath"].replace("/", os.sep)
        target_dir = self.model_root / "understanding" / install_relpath
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / "understanding_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if payload_name:
            (target_dir / payload_name).write_bytes(b"dummy-model")

    def test_normalize_understanding_config_uses_defaults(self):
        normalized = understanding_resource_service.normalize_understanding_config({})
        self.assertEqual(
            normalized["understanding"]["active_profile"],
            DEFAULT_UNDERSTANDING_CONFIG["active_profile"],
        )
        self.assertEqual(len(normalized["understanding"]["profiles"]), 1)

    def test_scan_understanding_components_reports_missing_files(self):
        install_relpath = LOCAL_COMPONENT_MANIFEST["install_relpath"].replace("/", os.sep)
        target_dir = self.model_root / "understanding" / install_relpath
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / "understanding_manifest.json").write_text(
            json.dumps(LOCAL_COMPONENT_MANIFEST, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        components = understanding_resource_service.scan_understanding_components(str(self.model_root))

        self.assertEqual(len(components), 1)
        self.assertFalse(components[0]["installed"])
        self.assertIn("missing required files", components[0]["error"])

    def test_understanding_ready_false_when_components_missing(self):
        config = {"understanding": DEFAULT_UNDERSTANDING_CONFIG}
        with (
            patch(
                "src.services.understanding_resource_service.get_configured_model_dir",
                return_value=str(self.model_root),
            ),
            patch(
                "src.services.understanding_resource_service.get_builtin_profiles_dir",
                return_value=str(self.builtin_profiles.parent),
            ),
            patch(
                "src.services.understanding_resource_service.load_profile_manifest",
                return_value=understanding_resource_service.validate_profile_manifest(
                    json.loads((self.builtin_profiles / "profile_manifest.json").read_text(encoding="utf-8")),
                    profile_dir=str(self.builtin_profiles),
                ),
            ),
        ):
            status = understanding_resource_service.get_understanding_resource_status(config=config)

        self.assertFalse(status["understanding_ready"])
        self.assertEqual(status["active_understanding_profile"], "vision_baseline_v1")
        self.assertGreaterEqual(len(status["missing_components"]), 1)

    def test_understanding_ready_true_when_caption_ready(self):
        self._install_component(CAPTION_MANIFEST)
        config = {"understanding": DEFAULT_UNDERSTANDING_CONFIG}

        with (
            patch(
                "src.services.understanding_resource_service.get_configured_model_dir",
                return_value=str(self.model_root),
            ),
            patch(
                "src.services.understanding_resource_service.get_builtin_profiles_dir",
                return_value=str(self.builtin_profiles.parent),
            ),
            patch(
                "src.services.understanding_resource_service.probe_remote_vlm",
                return_value={"reachable": True, "model_available": True, "error": ""},
            ),
        ):
            status = understanding_resource_service.get_understanding_resource_status(config=config)

        self.assertTrue(status["understanding_ready"])
        self.assertEqual(status["missing_components"], [])
        self.assertEqual(status["optional_missing_components"], [])

    def test_understanding_ready_true_when_profile_components_installed(self):
        self._install_component(CAPTION_MANIFEST)
        config = {"understanding": DEFAULT_UNDERSTANDING_CONFIG}

        with (
            patch(
                "src.services.understanding_resource_service.get_configured_model_dir",
                return_value=str(self.model_root),
            ),
            patch(
                "src.services.understanding_resource_service.get_builtin_profiles_dir",
                return_value=str(self.builtin_profiles.parent),
            ),
            patch(
                "src.services.understanding_resource_service.probe_remote_vlm",
                return_value={"reachable": True, "model_available": True, "error": ""},
            ),
        ):
            status = understanding_resource_service.get_understanding_resource_status(config=config)

        self.assertTrue(status["understanding_ready"])
        self.assertEqual(status["missing_components"], [])
        self.assertEqual(len(status["installed_components"]), 1)

    def test_understanding_ready_true_without_remote_probe_when_caption_installed(self):
        self._install_component(CAPTION_MANIFEST)
        config = {"understanding": DEFAULT_UNDERSTANDING_CONFIG}

        with (
            patch(
                "src.services.understanding_resource_service.get_configured_model_dir",
                return_value=str(self.model_root),
            ),
            patch(
                "src.services.understanding_resource_service.get_builtin_profiles_dir",
                return_value=str(self.builtin_profiles.parent),
            ),
            patch(
                "src.services.understanding_resource_service.probe_remote_vlm",
                side_effect=AssertionError("probe_remote_vlm should not run when probe_remote=False"),
            ),
        ):
            status = understanding_resource_service.get_understanding_resource_status(
                config=config,
                probe_remote=False,
            )

        self.assertTrue(status["understanding_ready"])
        self.assertEqual(status["missing_components"], [])
        self.assertTrue(status["remote_vlm"].get("skipped"))

    def test_understanding_resource_status_can_skip_install_bootstrap(self):
        with patch(
            "src.services.understanding_resource_service.ensure_understanding_profiles_installed",
            side_effect=AssertionError("bootstrap profiles should be skipped"),
        ):
            with patch(
                "src.services.understanding_resource_service.ensure_understanding_components_installed",
                side_effect=AssertionError("bootstrap components should be skipped"),
            ):
                status = understanding_resource_service.get_understanding_resource_status(
                    config={"understanding": DEFAULT_UNDERSTANDING_CONFIG},
                    model_dir=str(self.model_root),
                    probe_remote=False,
                    install_bootstrap=False,
                )
        self.assertIn("understanding_ready", status)

    def test_ensure_understanding_profiles_installed_copies_builtin_profile(self):
        with patch(
            "src.services.understanding_resource_service.get_builtin_profiles_dir",
            return_value=str(self.builtin_profiles.parent),
        ):
            installed = understanding_resource_service.ensure_understanding_profiles_installed(str(self.model_root))

        self.assertEqual(installed, ["vision_baseline_v1"])
        installed_manifest = self.model_root / "understanding" / "profiles" / "vision_baseline_v1" / "profile_manifest.json"
        self.assertTrue(installed_manifest.is_file())


class UnderstandingCaptionLanguageTests(unittest.TestCase):
    def test_finalize_remote_vlm_settings_uses_chinese_prompt(self):
        settings = understanding_resource_service.finalize_remote_vlm_settings(
            {
                "understanding_mode": "tags",
                "caption_language": "zh",
                "base_url": "http://127.0.0.1:1234/v1",
                "model": "qwen3-vl-8b-instruct",
            }
        )
        self.assertEqual(settings["caption_language"], "zh")
        self.assertIn("标签", settings["prompt"])
        self.assertIn("JSON", settings["prompt"])

    def test_finalize_remote_vlm_settings_uses_english_prompt(self):
        settings = understanding_resource_service.finalize_remote_vlm_settings(
            {
                "understanding_mode": "tags",
                "caption_language": "en",
                "base_url": "http://127.0.0.1:1234/v1",
                "model": "qwen3-vl-8b-instruct",
            }
        )
        self.assertEqual(settings["caption_language"], "en")
        self.assertTrue(settings["prompt"].startswith("Task: short tags for text-search"))


    def test_get_remote_vlm_settings_infers_legacy_english_prompt(self):
        config = {
            "understanding": {
                **DEFAULT_UNDERSTANDING_CONFIG,
                "remote_vlm": {
                    "base_url": "http://127.0.0.1:1234/v1",
                    "model": "qwen3-vl-8b-instruct",
                    "prompt": understanding_resource_service.CAPTION_LANGUAGE_PROMPTS["en"],
                },
            }
        }
        settings = understanding_resource_service.get_remote_vlm_settings(config)
        self.assertEqual(settings["caption_language"], "en")

    def test_legacy_summary_mode_uses_tag_prompt(self):
        tag_settings = understanding_resource_service.finalize_remote_vlm_settings(
            {"understanding_mode": "tags", "caption_language": "zh"}
        )
        summary_settings = understanding_resource_service.finalize_remote_vlm_settings(
            {"understanding_mode": "summary", "caption_language": "zh"}
        )
        self.assertEqual(
            understanding_resource_service.normalize_understanding_mode("summary"),
            understanding_resource_service.UNDERSTANDING_MODE_SUMMARY,
        )
        self.assertNotIn(
            understanding_resource_service.UNDERSTANDING_MODE_SUMMARY,
            understanding_resource_service.SUPPORTED_UNDERSTANDING_MODES,
        )
        self.assertIn(
            understanding_resource_service.UNDERSTANDING_MODE_SUMMARY,
            understanding_resource_service.SPLIT_UNDERSTANDING_MODES,
        )
        # Legacy summary mode still normalizes, but chunk prompt falls back to tags.
        self.assertEqual(summary_settings["understanding_mode"], "summary")
        self.assertEqual(tag_settings["prompt"], summary_settings["prompt"])
        self.assertIn("标签", summary_settings["prompt"])

    def test_mode_switches_chunk_prompt(self):
        tag_settings = understanding_resource_service.finalize_remote_vlm_settings(
            {"understanding_mode": "tags", "caption_language": "zh"}
        )
        motion_settings = understanding_resource_service.finalize_remote_vlm_settings(
            {"understanding_mode": "motion", "caption_language": "zh"}
        )
        self.assertIn("标签", tag_settings["prompt"])
        self.assertIn("抽帧", motion_settings["prompt"])
        self.assertIn("visible", motion_settings["prompt"])
        self.assertIn("change", motion_settings["prompt"])
        self.assertNotIn("inferred_weight", motion_settings["prompt"])
        self.assertIn("剪辑", motion_settings["prompt"])
        self.assertIn("切点", motion_settings["prompt"])
        self.assertIn("主体", motion_settings["prompt"])
        self.assertIn("正反打", motion_settings["prompt"])
        self.assertIn("表情", motion_settings["prompt"])
        self.assertIn("镜头运动", motion_settings["prompt"])
        self.assertIn("仍在进行", motion_settings["prompt"])
        self.assertNotIn("tags", motion_settings["prompt"].lower())
        self.assertNotIn("标签", motion_settings["prompt"])
        self.assertNotEqual(motion_settings["prompt"], tag_settings["prompt"])
        motion_en = understanding_resource_service.finalize_remote_vlm_settings(
            {"understanding_mode": "motion", "caption_language": "en"}
        )
        self.assertIn("editing", motion_en["prompt"])
        self.assertIn("visible", motion_en["prompt"])
        self.assertIn("change", motion_en["prompt"])
        self.assertIn("still in progress", motion_en["prompt"])
        self.assertNotIn("inferred_weight", motion_en["prompt"])
        self.assertNotIn("tags", motion_en["prompt"].lower())
        self.assertIn("文搜找片", tag_settings["prompt"])
        self.assertIn("人物外貌/服饰", tag_settings["prompt"])
        self.assertIn("有则写、无则跳过", tag_settings["prompt"])
        self.assertIn("景别", tag_settings["prompt"])

    def test_finalize_uses_custom_prompts_when_enabled(self):
        settings = understanding_resource_service.finalize_remote_vlm_settings(
            {
                "understanding_mode": "tags",
                "caption_language": "zh",
                "use_custom_prompts": True,
                "custom_caption_prompt": "  Custom caption only.  ",
                "custom_summary_prompt": "Custom summary only.",
                "base_url": "http://127.0.0.1:1234/v1",
                "model": "qwen3-vl-8b-instruct",
            }
        )
        self.assertTrue(settings["use_custom_prompts"])
        self.assertEqual(settings["prompt"], "Custom caption only.")
        self.assertNotIn("custom_summary_prompt", settings)
        self.assertNotIn("custom_description_prompt", settings)

    def test_custom_prompt_empty_falls_back_to_language_default(self):
        settings = understanding_resource_service.finalize_remote_vlm_settings(
            {
                "understanding_mode": "tags",
                "caption_language": "en",
                "use_custom_prompts": True,
                "custom_caption_prompt": "",
                "custom_summary_prompt": "Only summary customized.",
                "base_url": "http://127.0.0.1:1234/v1",
                "model": "qwen3-vl-8b-instruct",
            }
        )
        self.assertTrue(settings["prompt"].startswith("Task: short tags for text-search"))

        self.assertNotIn("custom_summary_prompt", settings)

    def test_finalize_remote_vlm_settings_preserves_api_key(self):
        settings = understanding_resource_service.finalize_remote_vlm_settings(
            {
                "provider_mode": "cloud",
                "provider_preset": "openai",
                "base_url": "https://api.openai.com/v1",
                "model": "gpt-4o",
                "api_keys": {"openai": " sk-secret "},
            }
        )
        self.assertEqual(settings["api_keys"]["openai"], "sk-secret")

    def test_finalize_remote_vlm_settings_keeps_api_keys_per_preset(self):
        settings = understanding_resource_service.finalize_remote_vlm_settings(
            {
                "provider_mode": "cloud",
                "provider_preset": "openai",
                "base_url": "https://api.openai.com/v1",
                "model": "gpt-4o",
                "api_keys": {
                    "dashscope": "qwen-key",
                    "openai": "openai-key",
                },
            }
        )
        self.assertEqual(settings["api_keys"]["dashscope"], "qwen-key")
        self.assertEqual(settings["api_keys"]["openai"], "openai-key")

    def test_get_remote_vlm_api_key_for_preset_reads_stored_map(self):
        key = understanding_resource_service.get_remote_vlm_api_key_for_preset(
            {
                "provider_mode": "cloud",
                "provider_preset": "openai",
                "api_keys": {"openai": "openai-key", "dashscope": "qwen-key"},
            },
            "dashscope",
            mode="cloud",
        )
        self.assertEqual(key, "qwen-key")

    def test_build_remote_vlm_auth_headers(self):
        cloud_settings = {
            "provider_mode": "cloud",
            "provider_preset": "openai",
            "api_keys": {"openai": "abc"},
        }
        self.assertEqual(
            understanding_resource_service.build_remote_vlm_auth_headers(cloud_settings),
            {"Authorization": "Bearer abc"},
        )
        self.assertEqual(understanding_resource_service.build_remote_vlm_auth_headers({}), {})
        self.assertEqual(
            understanding_resource_service.build_remote_vlm_auth_headers(
                {"provider_mode": "cloud", "provider_preset": "openai", "api_keys": {"openai": "  "}}
            ),
            {},
        )

    def test_resolve_remote_vlm_provider_settings_infers_cloud_from_api_key(self):
        mode, preset = understanding_resource_service.resolve_remote_vlm_provider_settings(
            {
                "base_url": "https://example.com/v1",
                "api_keys": {"openai": "sk-test"},
                "model": "gpt-4o",
            }
        )
        self.assertEqual(mode, understanding_resource_service.REMOTE_VLM_MODE_CLOUD)
        self.assertEqual(preset, understanding_resource_service.REMOTE_VLM_PRESET_CUSTOM)

    def test_resolve_remote_vlm_provider_settings_infers_lm_studio(self):
        mode, preset = understanding_resource_service.resolve_remote_vlm_provider_settings(
            {"base_url": "http://127.0.0.1:1234/v1", "model": "qwen3-vl-8b-instruct"}
        )
        self.assertEqual(mode, understanding_resource_service.REMOTE_VLM_MODE_LOCAL)
        self.assertEqual(preset, "lm_studio")

    def test_finalize_remote_vlm_settings_keeps_api_keys_for_local_mode(self):
        settings = understanding_resource_service.finalize_remote_vlm_settings(
            {
                "provider_mode": "local",
                "provider_preset": "lm_studio",
                "api_keys": {"dashscope": "qwen-key", "openai": "openai-key"},
            }
        )
        self.assertEqual(settings["provider_mode"], "local")
        self.assertEqual(settings["api_keys"]["dashscope"], "qwen-key")
        self.assertEqual(settings["api_keys"]["openai"], "openai-key")

    def test_probe_remote_vlm_requires_cloud_api_key(self):
        probe = understanding_resource_service.probe_remote_vlm(
            {
                "understanding": {
                    "remote_vlm": {
                        "provider_mode": "cloud",
                        "provider_preset": "openai",
                        "base_url": "https://api.openai.com/v1",
                        "model": "gpt-4o",
                        "api_keys": {},
                    }
                }
            }
        )
        self.assertEqual(probe.get("error_code"), "cloud_api_key_required")

    def test_probe_remote_vlm_model_not_found_lists_samples(self):
        response_body = json.dumps({"data": [{"id": "gpt-4o-mini"}, {"id": "gpt-4.1"}]}).encode("utf-8")
        config = {
            "understanding": {
                "remote_vlm": {
                    "provider_mode": "cloud",
                    "provider_preset": "openai",
                    "base_url": "https://api.openai.com/v1",
                    "model": "gpt-4o",
                    "api_keys": {"openai": "sk-test"},
                }
            }
        }
        with patch(
            "src.services.cancellable_http.urlopen_read_with_deadline",
            return_value=(200, response_body),
        ):
            probe = understanding_resource_service.probe_remote_vlm(
                config,
                timeout_sec=3.0,
                vision_probe=False,
            )
        self.assertTrue(probe.get("reachable"))
        self.assertTrue(probe.get("model_available"))
        self.assertTrue(probe.get("model_unlisted"))
        self.assertEqual(probe.get("error_code"), "model_unlisted")
        self.assertIn("gpt-4o-mini", probe.get("available_models") or [])

    def test_finalize_rewrites_retired_dashscope_vision_id(self):
        settings = understanding_resource_service.finalize_remote_vlm_settings(
            {
                "provider_mode": "cloud",
                "provider_preset": "dashscope",
                "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "model": "qwen-vl-max",
            }
        )
        self.assertEqual(settings["model"], "qwen3-vl-plus")

    def test_finalize_keeps_retired_name_on_a_local_endpoint(self):
        settings = understanding_resource_service.finalize_remote_vlm_settings(
            {
                "provider_mode": "local",
                "provider_preset": "custom",
                "base_url": "http://127.0.0.1:1234/v1",
                "model": "qwen-vl-max",
            }
        )
        self.assertEqual(settings["model"], "qwen-vl-max")

    def test_pick_available_vlm_model_skips_text_only_ids(self):
        chosen = understanding_resource_service.pick_available_vlm_model(
            "qwen-vl-max",
            ["qwen-plus", "qwen-max", "qwen3-vl-plus"],
        )
        self.assertEqual(chosen, "qwen3-vl-plus")
        unchanged = understanding_resource_service.pick_available_vlm_model(
            "my-vision",
            ["qwen-plus", "qwen-max"],
        )
        self.assertEqual(unchanged, "my-vision")

    def test_probe_dashscope_missing_catalog_row_stays_usable(self):
        response_body = json.dumps({"data": [{"id": "qwen-plus"}]}).encode("utf-8")
        config = {
            "understanding": {
                "remote_vlm": {
                    "provider_mode": "cloud",
                    "provider_preset": "dashscope",
                    "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                    "model": "qwen-vl-max",
                    "api_keys": {"dashscope": "sk-test"},
                }
            }
        }
        with patch(
            "src.services.cancellable_http.urlopen_read_with_deadline",
            return_value=(200, response_body),
        ) as mock_read:
            probe = understanding_resource_service.probe_remote_vlm(config, timeout_sec=3.0)
        mock_read.assert_called_once()
        self.assertLessEqual(mock_read.call_args.kwargs.get("max_bytes", 99999), 8192)
        self.assertTrue(probe.get("reachable"))
        self.assertTrue(probe.get("model_available"))
        self.assertTrue(probe.get("model_unlisted"))
        self.assertEqual(probe.get("error_code"), "model_unlisted")
        self.assertEqual(probe.get("configured_model"), "qwen3-vl-plus")

    def test_probe_siliconflow_unlisted_passes_with_vision_probe(self):
        config = {
            "understanding": {
                "remote_vlm": {
                    "provider_mode": "cloud",
                    "provider_preset": "siliconflow",
                    "base_url": "https://api.siliconflow.cn/v1",
                    "model": "Qwen/Qwen2.5-VL-32B-Instruct",
                    "api_keys": {"siliconflow": "sk-test"},
                }
            }
        }
        catalog_body = json.dumps({"data": [{"id": "BAAI/bge-m3"}]}).encode("utf-8")
        with patch(
            "src.services.cancellable_http.urlopen_read_with_deadline",
            return_value=(200, catalog_body),
        ), patch(
            "src.core.understanding.components.remote_vl_caption.probe_remote_vl_vision",
            return_value={"ok": True, "detail": "OK"},
        ):
            probe = understanding_resource_service.probe_remote_vlm(
                config,
                timeout_sec=3.0,
                vision_probe=True,
            )
        self.assertTrue(probe.get("vision_probed"))
        self.assertTrue(probe.get("model_available"))
        self.assertTrue(probe.get("model_unlisted"))

    def test_probe_dashscope_fast_auth_failure(self):
        config = {
            "understanding": {
                "remote_vlm": {
                    "provider_mode": "cloud",
                    "provider_preset": "dashscope",
                    "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                    "model": "qwen3-vl-plus",
                    "api_keys": {"dashscope": "bad-key"},
                }
            }
        }
        with patch(
            "src.services.cancellable_http.urlopen_read_with_deadline",
            return_value=(401, b'{"error":"invalid"}'),
        ):
            probe = understanding_resource_service.probe_remote_vlm(config, timeout_sec=5.0)
        self.assertEqual(probe.get("error_code"), "auth_failed")
        self.assertFalse(probe.get("reachable"))


if __name__ == "__main__":
    unittest.main()
