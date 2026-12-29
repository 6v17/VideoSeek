"""Smoke tests for the thin VideoSeek plugin registry."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.app import plugins as plugin_mod
from src.app.plugins import (
    PLUGIN_PROVIDED_WINDOW_METHODS,
    FeatureHooks,
    discover_plugin_module_names,
    get_registry,
    load_plugins,
    reset_registry_for_tests,
    resolve_nav_page_order,
)


class _DummyFeature(FeatureHooks):
    def __init__(self):
        self.inited = False

    def on_init(self, window):
        self.inited = True


class PluginRegistryTests(unittest.TestCase):
    def setUp(self):
        reset_registry_for_tests()

    def tearDown(self):
        reset_registry_for_tests()

    def test_plugin_window_methods_are_called_here_and_defined_elsewhere(self):
        root = Path(__file__).resolve().parents[1]
        sources = []
        for folder in ("ui", "src"):
            for path in (root / folder).rglob("*.py"):
                sources.append(path.read_text(encoding="utf-8"))
        combined = "\n".join(sources)
        for name in PLUGIN_PROVIDED_WINDOW_METHODS:
            self.assertIn(f"self.{name}(", combined)
            self.assertNotIn(f"def {name}(", combined)

    def test_resolve_nav_inserts_after_anchor(self):
        registry = get_registry()
        registry.register_page(
            "clone",
            label_key="nav_clone",
            factory=lambda: object(),
            insert_after="understanding",
        )
        order = resolve_nav_page_order(registry=registry)
        self.assertEqual(
            order,
            ("search", "library", "understanding", "clone", "settings"),
        )

    def test_register_page_accepts_visible_fn(self):
        registry = get_registry()
        registry.register_page(
            "clone",
            label_key="nav_clone",
            factory=lambda: object(),
            visible_fn=lambda: False,
        )
        self.assertFalse(registry.pages[0].visible_fn())

    def test_package_kind_reserved_names_rejected(self):
        with self.assertRaises(ValueError):
            get_registry().register_package_kind(
                "search",
                detect_fn=lambda _p: False,
                import_fn=lambda *_a, **_k: {},
            )

    def test_load_plugins_calls_register(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / "videoseek_plugin_dummy"
            pkg.mkdir()
            (pkg / "__init__.py").write_text(
                "def register(registry):\n"
                "    registry.register_i18n({'nav_dummy': 'Dummy'}, {'nav_dummy': 'Dummy'})\n"
                "    registry.register_page('dummy', label_key='nav_dummy', factory=lambda: object())\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"VIDEOSEEK_PLUGINS": "videoseek_plugin_dummy"}, clear=False):
                import sys

                sys.path.insert(0, tmp)
                try:
                    reset_registry_for_tests()
                    loaded = load_plugins(["videoseek_plugin_dummy"])
                finally:
                    sys.path.remove(tmp)
            self.assertIn("videoseek_plugin_dummy", loaded.loaded_modules)
            self.assertTrue(any(p.page_id == "dummy" for p in loaded.pages))

    def test_discover_from_env(self):
        with patch.dict(os.environ, {"VIDEOSEEK_PLUGINS": "a,b;c"}, clear=False):
            with patch.object(plugin_mod, "_profile_plugins_path", return_value=""):
                with patch.object(plugin_mod, "_module_importable", return_value=False):
                    with patch.object(plugin_mod, "_sibling_plugin_packages", return_value=[]):
                        with patch.object(plugin_mod, "ensure_plugin_search_paths", return_value=[]):
                            self.assertEqual(discover_plugin_module_names(), ["a", "b", "c"])

    def test_sibling_scan_finds_any_plugin_repo_beside_the_app(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "VideoSeek"
            (app / "src").mkdir(parents=True)
            for folder, package in (
                ("videoseek-plugin-timeline", "videoseek_plugin_timeline"),
                ("VideoSeek-plugin-clone", "videoseek_plugin_clone"),
                ("videoseek-plugin-empty", None),
                ("MediaStudio", None),
            ):
                root = Path(tmp) / folder
                root.mkdir()
                if package:
                    (root / package).mkdir()
                    (root / package / "__init__.py").write_text("", encoding="utf-8")
            with patch.object(plugin_mod, "_app_repo_root", return_value=str(app)):
                found = plugin_mod._sibling_plugin_packages()
                self.assertEqual(
                    sorted(module for _root, module in found),
                    ["videoseek_plugin_clone", "videoseek_plugin_timeline"],
                )
                self.assertNotIn(tmp, sys.path)
                with patch.dict(os.environ, {"VIDEOSEEK_PLUGINS": "", "VIDEOSEEK_PLUGIN_PATHS": ""}, clear=False):
                    with patch.object(plugin_mod, "_profile_plugins_path", return_value=""):
                        with patch.object(plugin_mod, "_module_importable", return_value=False):
                            names = discover_plugin_module_names()
                self.assertEqual(
                    names,
                    ["videoseek_plugin_clone", "videoseek_plugin_timeline"],
                )
                self.assertIn(str(Path(tmp) / "videoseek-plugin-timeline"), sys.path)
            sys.path[:] = [p for p in sys.path if not str(p).startswith(tmp)]

    def test_pre_app_hook_runs_once_before_register(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "videoseek_plugin_early"
            pkg.mkdir()
            (pkg / "__init__.py").write_text(
                "CALLS = []\n"
                "def pre_app(registry):\n"
                "    CALLS.append('pre_app')\n"
                "def register(registry):\n"
                "    CALLS.append('register')\n",
                encoding="utf-8",
            )
            sys.path.insert(0, tmp)
            try:
                reset_registry_for_tests()
                early = plugin_mod.run_pre_app_hooks(["videoseek_plugin_early"])
                # The second pass registers; pre_app is not called twice.
                loaded = load_plugins(["videoseek_plugin_early"])
                plugin_mod.run_pre_app_hooks(["videoseek_plugin_early"])
                calls = list(sys.modules["videoseek_plugin_early"].CALLS)
            finally:
                sys.path.remove(tmp)
                sys.modules.pop("videoseek_plugin_early", None)
            self.assertEqual(early.pre_app_done, ["videoseek_plugin_early"])
            self.assertEqual(loaded.loaded_modules, ["videoseek_plugin_early"])
            self.assertEqual(calls, ["pre_app", "register"])

    def test_pre_app_without_the_hook_is_still_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "videoseek_plugin_plain"
            pkg.mkdir()
            (pkg / "__init__.py").write_text("def register(registry):\n    pass\n", encoding="utf-8")
            sys.path.insert(0, tmp)
            try:
                reset_registry_for_tests()
                early = plugin_mod.run_pre_app_hooks(["videoseek_plugin_plain"])
                load_plugins(["videoseek_plugin_plain"])
            finally:
                sys.path.remove(tmp)
                sys.modules.pop("videoseek_plugin_plain", None)
            self.assertEqual(early.pre_app_done, ["videoseek_plugin_plain"])
            self.assertEqual(early.loaded_modules, ["videoseek_plugin_plain"])

    def test_register_page_can_hide_builtin_pages(self):
        registry = get_registry()
        registry.register_page(
            "drafts",
            label_key="nav_drafts",
            factory=lambda: object(),
            insert_after="search",
            hides=("understanding",),
        )
        registry.hide_pages("understanding", "gallery", " ")
        self.assertEqual(registry.hidden_pages, ["understanding", "gallery"])
        # Hidden pages stay in the order: the stack keeps its indices.
        self.assertEqual(
            resolve_nav_page_order(("search", "library", "understanding", "settings"), registry),
            ("search", "drafts", "library", "understanding", "settings"),
        )

    def test_service_hooks_validate_and_reject_duplicates(self):
        registry = get_registry()
        registry.register_api_route("post", "/api/v1/widgets", lambda body: {"ok": True}, timeout_sec=5)
        self.assertEqual(registry.api_routes[0].method, "POST")
        self.assertEqual(registry.api_routes[0].timeout_sec, 5.0)
        with self.assertRaises(ValueError):
            registry.register_api_route("post", "/api/v1/widgets", lambda body: {})  # same route
        with self.assertRaises(ValueError):
            registry.register_api_route("GET", "/widgets", lambda: {})  # outside /api/
        with self.assertRaises(ValueError):
            registry.register_api_route("TRACE", "/api/v1/widgets/trace", lambda: {})
        with self.assertRaises(ValueError):
            registry.register_export_format("fcpxml", lambda request: {}, timeout_sec=1)  # built-in
        with self.assertRaises(TypeError):
            registry.register_export_format("mp4", lambda request: {})  # a render needs its timeout
        registry.register_export_format("mp4", lambda request: {}, timeout_sec=900, description="renders")
        with self.assertRaises(ValueError):
            registry.register_export_format("mp4", lambda request: {}, timeout_sec=900)
        registry.register_mcp_tool({"name": "drafts", "inputSchema": {}}, lambda *a, **k: (200, {}))
        with self.assertRaises(ValueError):
            registry.register_mcp_tool({"name": "drafts"}, lambda *a, **k: (200, {}))
        with self.assertRaises(ValueError):
            registry.register_mcp_tool({}, lambda *a, **k: (200, {}))
        with self.assertRaises(ValueError):
            registry.register_health_provider("not callable")
        with self.assertRaises(ValueError):
            registry.register_settings_drill("k", "t", None, lambda: "")
        with self.assertRaises(ValueError):
            registry.register_style("QLabel{}")

    def test_export_format_answers_to_its_aliases(self):
        registry = get_registry()
        registry.register_export_format("mp4", lambda request: {}, timeout_sec=900, aliases=("video", "render"))
        self.assertEqual(registry.export_format("mp4").format, "mp4")
        self.assertEqual(registry.export_format(" video ").format, "mp4")
        self.assertIsNone(registry.export_format("gif"))
        self.assertEqual(list(registry.export_formats), ["mp4"])  # the tool advertises the name alone
        with self.assertRaises(ValueError):
            registry.register_export_format("render", lambda request: {}, timeout_sec=900)  # alias taken
        with self.assertRaises(ValueError):
            registry.register_export_format("gif", lambda request: {}, timeout_sec=1, aliases=("mp4",))

    def test_plugin_health_merges_providers_and_skips_a_broken_one(self):
        registry = get_registry()
        registry.register_health_provider(lambda: {"capabilities": {"draft_edit": True}, "limits": {"max_drafts": 3}})
        registry.register_health_provider(lambda: {"capabilities": {"draft_edit": False}, "limits": {"other": 1}})
        registry.register_health_provider(lambda: (_ for _ in ()).throw(RuntimeError("down")))
        capabilities, limits = registry.plugin_health()
        self.assertEqual(capabilities, {"draft_edit": False})
        self.assertEqual(limits, {"max_drafts": 3, "other": 1})

    def test_classify_uses_plugin_kind(self):
        from src.services.understanding_import_service import classify_package_zip

        get_registry().register_package_kind(
            "clone",
            detect_fn=lambda path: str(path).endswith("clone.zip"),
            import_fn=lambda *_a, **_k: {"component_id": "x"},
        )
        with patch(
            "src.services.understanding_import_service.zip_has_root_file",
            return_value=False,
        ), patch(
            "src.services.understanding_import_service.zip_contains_file_suffix",
            return_value=False,
        ):
            self.assertEqual(classify_package_zip("foo-clone.zip"), "clone")
            self.assertEqual(classify_package_zip("other.zip"), "unknown")

        with patch(
            "src.services.understanding_import_service.zip_has_root_file",
            return_value=True,
        ), patch(
            "src.services.understanding_import_service.zip_contains_file_suffix",
            return_value=False,
        ):
            with self.assertRaises(RuntimeError):
                classify_package_zip("foo-clone.zip")

    def test_get_texts_merges_overlay(self):
        from src.app.i18n import get_texts

        get_registry().register_i18n(
            {"nav_clone": "视频克隆", "plugin_marker": "插件"},
            {"nav_clone": "Video Clone", "plugin_marker": "Plugin"},
        )
        zh = get_texts("zh")
        en = get_texts("en")
        self.assertEqual(zh.get("plugin_marker"), "插件")
        self.assertEqual(en.get("plugin_marker"), "Plugin")
        self.assertEqual(zh.get("nav_clone"), "克隆")
        self.assertEqual(en.get("nav_clone"), "Clone")
        self.assertEqual(en.get("nav_library"), "Library")
        self.assertEqual(en.get("nav_understanding"), "Understanding")
        self.assertEqual(zh.get("nav_understanding"), "视频理解")


if __name__ == "__main__":
    unittest.main()
