import importlib.util
import sys
import types
import unittest
import re as std_re
from unittest.mock import MagicMock, patch


def _stub_if_missing(module_name, factory):
    if importlib.util.find_spec(module_name) is not None:
        return
    sys.modules.setdefault(module_name, factory())


_stub_if_missing("cv2", lambda: types.SimpleNamespace())
_stub_if_missing("onnxruntime", lambda: types.SimpleNamespace())
_stub_if_missing("faiss", lambda: types.SimpleNamespace())
_stub_if_missing("ftfy", lambda: types.SimpleNamespace(fix_text=lambda text: text))
_stub_if_missing("regex", lambda: std_re)

_USE_PYSIDE_STUB = importlib.util.find_spec("PySide6") is None


class _Signal:
    def __init__(self, *args, **kwargs):
        self._subscribers = []

    def connect(self, callback):
        self._subscribers.append(callback)

    def emit(self, *args, **kwargs):
        for callback in list(self._subscribers):
            callback(*args, **kwargs)


def _install_lightweight_ui_stubs():
    if "ui.dialogs" not in sys.modules:
        dialogs_module = types.ModuleType("ui.dialogs")
        dialogs_module.ModelDownloadDialog = type("ModelDownloadDialog", (), {})
        sys.modules["ui.dialogs"] = dialogs_module

    if "ui.views.table_views" not in sys.modules:
        table_views_module = types.ModuleType("ui.views.table_views")

        def _populate_result_table(*_args, **_kwargs):
            return None

        table_views_module.populate_result_table = _populate_result_table
        sys.modules["ui.views.table_views"] = table_views_module

    workers_module = sys.modules.get("ui.workers")
    if workers_module is not None and getattr(workers_module, "__file__", None):
        return

    # Prefer the real workers module when importable (keeps SearchConfig etc.).
    try:
        import ui.workers as real_workers  # noqa: F401

        if getattr(real_workers, "__file__", None):
            return
    except Exception:
        pass

    workers_module = types.ModuleType("ui.workers")

    class _BaseWorker:
        def __init__(self, *args, **kwargs):
            self.progress_signal = _Signal()
            self.finished_signal = _Signal()
            self.error_signal = _Signal()
            self.result_ready = _Signal()
            self.finished = _Signal()
            self.thumb_ready = _Signal()

        def start(self):
            return None

        def quit(self):
            return None

        def wait(self, *_args, **_kwargs):
            return True

        def requestInterruption(self):
            return None

        def terminate(self):
            return None

        def isRunning(self):
            return False

    class _SearchConfig:
        def __init__(self, *args, **kwargs):
            for key, value in kwargs.items():
                setattr(self, key, value)

    workers_module.SearchConfig = _SearchConfig
    workers_module.ResourceDownloadWorker = _BaseWorker
    workers_module.SearchWorker = _BaseWorker
    workers_module.SearchWarmupWorker = _BaseWorker
    workers_module.PreviewWarmupWorker = _BaseWorker
    workers_module.LocalVectorDetailsWorker = _BaseWorker
    workers_module.ThumbLoader = _BaseWorker
    workers_module.IndexUpdateWorker = _BaseWorker
    sys.modules["ui.workers"] = workers_module


def _install_pyside_stub():
    if not _USE_PYSIDE_STUB:
        return

    for module_name in list(sys.modules):
        if module_name == "PySide6" or module_name.startswith("PySide6."):
            del sys.modules[module_name]

    if "PySide6" in sys.modules:
        return

    qtcore = types.ModuleType("PySide6.QtCore")
    qtgui = types.ModuleType("PySide6.QtGui")
    qtwidgets = types.ModuleType("PySide6.QtWidgets")

    class _QObject:
        def __init__(self, *args, **kwargs):
            pass

    class _SignalLocal:
        def __init__(self, *args, **kwargs):
            self._subscribers = []

        def connect(self, callback):
            self._subscribers.append(callback)

        def emit(self, *args, **kwargs):
            for callback in list(self._subscribers):
                callback(*args, **kwargs)

    class _Qt:
        AlignCenter = 0x84
        AlignHCenter = 4
        AlignVCenter = 0x80
        AlignBottom = 64
        WA_NativeWindow = 100
        WA_DontCreateNativeAncestors = 101
        Horizontal = 1
        Key_Space = 32

        class WidgetAttribute:
            WA_NativeWindow = 100
            WA_DontCreateNativeAncestors = 101

        class TextElideMode:
            ElideRight = 2

    class _StubMixin:
        def __getattr__(self, name):
            if name.startswith(("set", "add", "insert", "remove", "clear", "block")):
                return lambda *_args, **_kwargs: None
            raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")

    class _QLabel(_StubMixin):
        def __init__(self, *_args, **_kwargs):
            self._text = ""

        def setAlignment(self, *_args, **_kwargs):
            pass

        def setPixmap(self, *_args, **_kwargs):
            pass

        def setText(self, value):
            self._text = value

        def text(self):
            return self._text

        def setWordWrap(self, *_args, **_kwargs):
            pass

        def setObjectName(self, *_args, **_kwargs):
            pass

        def setMinimumHeight(self, *_args, **_kwargs):
            pass

        def setTextInteractionFlags(self, *_args, **_kwargs):
            pass

        def setVisible(self, *_args, **_kwargs):
            pass

    class _QUrl:
        def __init__(self, value=""):
            self.value = value

        @classmethod
        def fromLocalFile(cls, path):
            return cls(path)

    class _QTimer:
        def __init__(self, *_args, **_kwargs):
            self.timeout = _SignalLocal()

        def setInterval(self, *_args, **_kwargs):
            return None

        def start(self):
            return None

        def stop(self):
            return None

        @staticmethod
        def singleShot(*_args, **_kwargs):
            return None

    class _QThread:
        def __init__(self, *_args, **_kwargs):
            pass

        def start(self):
            return None

        def isRunning(self):
            return False

    class _WidgetBase(_StubMixin):
        def __init__(self, *_args, **_kwargs):
            self._enabled = True

        def setEnabled(self, value):
            self._enabled = bool(value)

        def isEnabled(self):
            return self._enabled

        def setMinimumHeight(self, *_args, **_kwargs):
            pass

        def setStyleSheet(self, *_args, **_kwargs):
            pass

        def setObjectName(self, *_args, **_kwargs):
            pass

        def setSizePolicy(self, *_args, **_kwargs):
            pass

        def setVisible(self, *_args, **_kwargs):
            pass

    class _QPushButton(_WidgetBase):
        def __init__(self, *_args, **_kwargs):
            super().__init__()
            self.clicked = _SignalLocal()
            self._text = ""

        def setText(self, value):
            self._text = value

        def text(self):
            return self._text

    class _QSlider(_WidgetBase):
        def __init__(self, *_args, **_kwargs):
            super().__init__()
            self.sliderPressed = _SignalLocal()
            self.sliderReleased = _SignalLocal()
            self._value = 0

        def setRange(self, *_args, **_kwargs):
            pass

        def setValue(self, value):
            self._value = value

        def value(self):
            return self._value

        def blockSignals(self, *_args, **_kwargs):
            pass

    class _QBoxLayout(_StubMixin):
        def __init__(self, *_args, **_kwargs):
            pass

        def addWidget(self, *_args, **_kwargs):
            pass

        def addLayout(self, *_args, **_kwargs):
            pass

        def setContentsMargins(self, *_args, **_kwargs):
            pass

        def setSpacing(self, *_args, **_kwargs):
            pass

    class _QDialog(_WidgetBase):
        def __init__(self, *_args, **_kwargs):
            super().__init__()
            self._fullscreen = False

        def setWindowTitle(self, *_args, **_kwargs):
            pass

        def resize(self, *_args, **_kwargs):
            pass

        def showNormal(self):
            self._fullscreen = False

        def showFullScreen(self):
            self._fullscreen = True

        def isFullScreen(self):
            return self._fullscreen

        def hide(self):
            pass

    class _QSizePolicy:
        class Policy:
            Fixed = 0
            Maximum = 4
            Preferred = 5
            Expanding = 7

    qtcore.QThread = _QThread
    qtcore.QObject = _QObject
    qtcore.Signal = _SignalLocal
    qtcore.Qt = _Qt
    qtcore.QUrl = _QUrl
    qtcore.QTimer = _QTimer
    qtwidgets.QLabel = _QLabel
    qtwidgets.QDialog = _QDialog
    qtwidgets.QFileDialog = type(
        "QFileDialog",
        (),
        {
            "getSaveFileName": staticmethod(lambda *_args, **_kwargs: ("", "")),
            "getOpenFileName": staticmethod(lambda *_args, **_kwargs: ("", "")),
            "getExistingDirectory": staticmethod(lambda *_args, **_kwargs: ""),
        },
    )
    qtwidgets.QHBoxLayout = _QBoxLayout
    qtwidgets.QVBoxLayout = _QBoxLayout
    qtwidgets.QPushButton = _QPushButton
    qtwidgets.QSlider = _QSlider
    qtwidgets.QWidget = _WidgetBase
    qtwidgets.QTableWidget = _WidgetBase
    qtwidgets.QAbstractItemView = type("QAbstractItemView", (), {"SelectRows": 1})
    qtwidgets.QSizePolicy = _QSizePolicy

    class _QApplication:
        @staticmethod
        def instance():
            return None

        @staticmethod
        def clipboard():
            return MagicMock()

    qtwidgets.QApplication = _QApplication
    qtgui.QFontMetrics = _QLabel
    qtgui.QColor = type("QColor", (), {"__init__": lambda self, *a, **k: None})
    qtgui.QPainter = type("QPainter", (), {"__init__": lambda self, *a, **k: None})
    qtgui.QPen = type("QPen", (), {"__init__": lambda self, *a, **k: None})

    pyside6 = types.ModuleType("PySide6")
    pyside6.__path__ = []
    sys.modules["PySide6"] = pyside6
    sys.modules["PySide6.QtCore"] = qtcore
    sys.modules["PySide6.QtGui"] = qtgui
    sys.modules["PySide6.QtWidgets"] = qtwidgets


IndexingController = None
PreviewController = None
PreviewDialog = None
RuntimeResourceController = None
SearchController = None
VlcPreviewPlayer = None


def setUpModule():
    global IndexingController, PreviewController
    global PreviewDialog, RuntimeResourceController, SearchController, VlcPreviewPlayer

    for module_name in (
        "ui.controllers.indexing_controller",
        "ui.controllers.runtime_resource_controller",
        "ui.controllers.preview_controller",
        "ui.playback.preview_dialog",
        "ui.controllers.search_controller",
        "ui.playback.vlc_player",
    ):
        sys.modules.pop(module_name, None)

    _install_lightweight_ui_stubs()
    _install_pyside_stub()
    if not _USE_PYSIDE_STUB:
        from PySide6.QtWidgets import QApplication

        if QApplication.instance() is None:
            QApplication([])

    from ui.controllers.indexing_controller import IndexingController as _IndexingController
    from ui.controllers.runtime_resource_controller import RuntimeResourceController as _RuntimeResourceController
    from ui.controllers.preview_controller import PreviewController as _PreviewController
    from ui.playback.preview_dialog import PreviewDialog as _PreviewDialog
    from ui.controllers.search_controller import SearchController as _SearchController
    from ui.playback.vlc_player import VlcPreviewPlayer as _VlcPreviewPlayer

    IndexingController = _IndexingController
    RuntimeResourceController = _RuntimeResourceController
    PreviewController = _PreviewController
    PreviewDialog = _PreviewDialog
    SearchController = _SearchController
    VlcPreviewPlayer = _VlcPreviewPlayer


def _make_parent_window():
    from PySide6.QtCore import QObject

    parent = QObject()
    parent.language = "zh"
    parent.is_dark_mode = True
    parent.texts = {
        "warning_title": "Warning",
        "download_models_unavailable": "Unavailable",
        "model_download_starting": "Preparing runtime resource download...",
        "searching": "Searching...",
        "no_results": "No results",
        "search_done": "Done in {duration:.2f}s | {count} results",
        "search_busy": "Search in progress, please wait…",
    }
    parent.show_info_dialog = MagicMock()
    parent.open_runtime_resource_folder = MagicMock()
    parent.handle_play = MagicMock()
    parent.handle_export_clip = MagicMock()
    parent.open_result_in_explorer = MagicMock()
    parent.media_player = MagicMock()
    parent.video_widget = MagicMock()
    parent.video_widget.winId.return_value = 123
    parent.search_page = MagicMock()
    parent.search_page.btn_search = MagicMock()
    parent.set_search_enabled = MagicMock()
    parent.set_search_stop_mode = MagicMock()
    parent.search_page.lbl_status = MagicMock()
    parent.search_page.result_view = MagicMock()
    parent.search_page.preview_placeholder = MagicMock()
    parent.preview_surface_stack = MagicMock()
    parent.result_table = MagicMock()
    parent.push_inference_status = MagicMock()
    parent.push_resources_status = MagicMock()
    return parent


def _make_host_widget():
    if _USE_PYSIDE_STUB:
        host = _make_host_widget()
        return host
    from PySide6.QtWidgets import QWidget

    return QWidget()


def _make_preview_dialog_parent():
    if _USE_PYSIDE_STUB:
        return MagicMock()
    return None


class RuntimeResourceControllerTests(unittest.TestCase):
    @patch("ui.controllers.runtime_resource_controller.get_runtime_resource_location_text", return_value="Resources")
    @patch("ui.controllers.runtime_resource_controller.ensure_runtime_resource_dirs")
    @patch("ui.controllers.runtime_resource_controller.get_runtime_resource_status")
    def test_check_resources_shows_dialog_when_missing(
        self,
        mock_get_status,
        mock_ensure_dirs,
        _mock_location_text,
    ):
        parent = _make_parent_window()
        controller = RuntimeResourceController(parent)
        dialog = MagicMock()
        controller._ensure_dialog = MagicMock(return_value=dialog)
        # Avoid QApplication.processEvents() under a long pytest session (native crash on Windows).
        controller._exec_runtime_resource_dialog = MagicMock(side_effect=lambda d: d.exec())
        mock_get_status.return_value = {
            "resources_ready": False,
            "display_files": ["clip_visual.onnx", "ffmpeg.exe"],
            "ffmpeg_ready": False,
            "model_ready": False,
            "download_enabled": True,
        }

        result = controller.check_resources(show_dialog=True)

        self.assertFalse(result)
        mock_ensure_dirs.assert_called_once()
        dialog.set_missing_state.assert_called_once_with(
            ["clip_visual.onnx", "ffmpeg.exe"],
            "Resources",
            download_enabled=True,
        )
        dialog.exec.assert_called_once()
        controller._exec_runtime_resource_dialog.assert_called_once_with(dialog)

    @patch("ui.controllers.runtime_resource_controller.get_texts")
    @patch("ui.controllers.runtime_resource_controller.get_runtime_resource_status")
    def test_start_download_shows_warning_when_unavailable(self, mock_get_status, mock_get_texts):
        parent = _make_parent_window()
        controller = RuntimeResourceController(parent)
        mock_get_status.return_value = {
            "download_enabled": False,
            "missing_model_files": ["clip_visual.onnx"],
            "ffmpeg_ready": False,
        }
        mock_get_texts.return_value = {
            "warning_title": "Warning",
            "download_models_unavailable": "Unavailable",
        }

        controller.start_download()

        parent.show_info_dialog.assert_called_once_with("Warning", "Unavailable", kind="warning")

    @patch("ui.controllers.runtime_resource_controller.ResourceDownloadWorker")
    @patch("ui.controllers.runtime_resource_controller.get_runtime_resource_status")
    def test_start_download_builds_worker_with_missing_flags(self, mock_get_status, mock_worker_cls):
        parent = _make_parent_window()
        controller = RuntimeResourceController(parent)
        dialog = MagicMock()
        controller._ensure_dialog = MagicMock(return_value=dialog)
        worker = MagicMock()
        worker.isRunning.return_value = False
        mock_worker_cls.return_value = worker
        mock_get_status.return_value = {
            "download_enabled": True,
            "missing_model_files": ["clip_visual.onnx"],
            "ffmpeg_ready": False,
        }

        controller.start_download()

        mock_worker_cls.assert_called_once_with(need_models=True, need_ffmpeg=True)
        dialog.set_progress_state.assert_called_once()
        worker.start.assert_called_once()


class IndexingControllerTests(unittest.TestCase):
    @patch("ui.controllers.indexing_controller.IndexUpdateWorker")
    def test_start_passes_rebuild_global_assets_flag_to_worker(self, mock_worker_cls):
        parent = _make_parent_window()
        controller = IndexingController(parent)
        worker = MagicMock()
        worker.isRunning.return_value = False
        mock_worker_cls.return_value = worker

        started = controller.start(target_lib="D:/videos", rebuild_global_assets=False)

        self.assertTrue(started)
        mock_worker_cls.assert_called_once_with(
            target_lib="D:/videos",
            force_cleanup_missing_files=False,
            cleanup_missing_entries=None,
            rebuild_global_assets=False,
            index_from_vectors_only=False,
            video_ids=None,
        )
        worker.start.assert_called_once()

    @patch("ui.controllers.indexing_controller.IndexUpdateWorker")
    def test_late_finish_keeps_the_newer_target(self, mock_worker_cls):
        parent = _make_parent_window()
        controller = IndexingController(parent)
        old_worker = MagicMock()
        new_worker = MagicMock()
        old_worker.isRunning.return_value = False
        new_worker.isRunning.return_value = False
        mock_worker_cls.side_effect = [old_worker, new_worker]
        finished = []
        controller.finished.connect(lambda *args: finished.append(args))

        self.assertTrue(controller.start(target_lib="D:/old", rebuild_global_assets=False))
        self.assertTrue(controller.start(target_lib="D:/new"))
        controller._finish_worker(old_worker, True, False, True, [])

        self.assertEqual(controller.current_target, "D:/new")
        self.assertEqual(finished[0][1], "D:/old")
        self.assertFalse(finished[0][5])
        self.assertIs(controller.worker, new_worker)

        old_worker.finished.connect.call_args.args[0]()
        self.assertIs(controller.worker, new_worker)
        old_worker.deleteLater.assert_called_once()
        new_worker.deleteLater.assert_not_called()

    @patch("ui.controllers.indexing_controller.LibraryRegisterWorker")
    def test_late_register_finish_keeps_the_newer_job(self, mock_worker_cls):
        parent = _make_parent_window()
        controller = IndexingController(parent)
        old_worker = MagicMock()
        new_worker = MagicMock()
        old_worker.isRunning.return_value = False
        new_worker.isRunning.return_value = False
        mock_worker_cls.side_effect = [old_worker, new_worker]
        finished = []
        controller.register_finished.connect(lambda *args: finished.append(args))

        self.assertTrue(
            controller.start_register(
                ["D:/old"],
                then_index=True,
                index_kwargs={"video_ids": ["a"]},
                context={"kind": "old"},
            )
        )
        self.assertTrue(
            controller.start_register(
                ["D:/new"],
                then_index=False,
                context={"kind": "new"},
            )
        )
        controller._finish_register_worker(old_worker, True, {"registered": 1})

        self.assertIs(controller.register_worker, new_worker)
        self.assertFalse(controller._register_then_index)
        self.assertEqual(controller._register_context, {"kind": "new"})
        self.assertTrue(finished[0][0])
        self.assertEqual(finished[0][1]["then_index"], True)
        self.assertEqual(finished[0][1]["kind"], "old")
        self.assertEqual(finished[0][1]["index_kwargs"], {"video_ids": ["a"]})
        self.assertEqual(finished[0][1]["registered"], 1)
        old_worker.deleteLater.assert_called_once()
        new_worker.deleteLater.assert_not_called()


# MobileBridgeControllerTests live in test_mobile_bridge_controller.py so they
# run before VLC/preview suites that have corrupted Windows CI heaps.


class SearchControllerTests(unittest.TestCase):
    @patch("ui.controllers.search_controller.SearchWorker")
    def test_start_search_disables_button_and_starts_worker(self, mock_worker_cls):
        parent = _make_parent_window()
        controller = SearchController(parent)
        worker = MagicMock()
        mock_worker_cls.return_value = worker

        controller.start_search("cat", True)

        parent.set_search_enabled.assert_called_with(False)
        parent.search_page.lbl_status.setText.assert_called_with("Searching...")
        mock_worker_cls.assert_called_once()
        config = mock_worker_cls.call_args.args[0]
        self.assertEqual(config.query, "cat")
        self.assertTrue(config.is_text)
        self.assertEqual(config.scope_library_paths, [])
        self.assertEqual(config.scope_video_paths, [])
        worker.start.assert_called_once()

    def test_replay_anchor_researches_when_settings_changed(self):
        parent = _make_parent_window()
        parent._run_text_search = MagicMock(return_value=True)
        controller = SearchController(parent)
        layer = MagicMock()
        layer.anchor = True
        layer.text = "室内"
        cut = MagicMock(anchor=False, text="人物")
        session = MagicMock()
        session.layers = [layer, cut]
        session.anchor_text = "室内"
        session.cache_key = ("old",)
        controller.condition_layers = session
        controller._condition_cache_key = MagicMock(return_value=("new",))

        self.assertTrue(controller.replay_anchor())
        self.assertEqual(session.layers, [layer, cut])
        parent._run_text_search.assert_called_once_with("室内", sync_ui=True)

    def test_replay_anchor_keeps_cuts_when_search_does_not_start(self):
        parent = _make_parent_window()
        parent._run_text_search = MagicMock(return_value=False)
        controller = SearchController(parent)
        layer = MagicMock(anchor=True, text="室内")
        cut = MagicMock(anchor=False, text="人物")
        session = MagicMock()
        session.layers = [layer, cut]
        session.anchor_text = "室内"
        session.cache_key = ("old",)
        controller.condition_layers = session
        controller._condition_cache_key = MagicMock(return_value=("new",))

        self.assertFalse(controller.replay_anchor())
        self.assertEqual(session.layers, [layer, cut])

    def test_replay_anchor_stays_put_when_settings_match(self):
        parent = _make_parent_window()
        parent._run_text_search = MagicMock(return_value=True)
        controller = SearchController(parent)
        session = MagicMock()
        session.layers = [MagicMock(anchor=True, text="室内")]
        session.anchor_text = "室内"
        session.cache_key = ("same",)
        controller.condition_layers = session
        controller._condition_cache_key = MagicMock(return_value=("same",))

        self.assertTrue(controller.replay_anchor())
        parent._run_text_search.assert_not_called()

    def test_replay_anchor_false_without_a_chip(self):
        parent = _make_parent_window()
        controller = SearchController(parent)
        self.assertFalse(controller.replay_anchor())

    @patch("ui.controllers.search_controller.shutdown_thread")
    @patch("ui.controllers.search_controller.SearchWorker")
    def test_start_search_stops_previous_worker(self, mock_worker_cls, mock_shutdown_thread):
        parent = _make_parent_window()
        controller = SearchController(parent)
        first_worker = MagicMock()
        second_worker = MagicMock()
        mock_worker_cls.side_effect = [first_worker, second_worker]

        controller.start_search("cat", True)
        controller.start_search("dog", True)

        mock_shutdown_thread.assert_called_once_with(
            first_worker, stop_first=True, allow_terminate=False, wait_ms=1500
        )
        self.assertIs(controller.worker, second_worker)
        second_worker.start.assert_called_once()

    @patch("ui.controllers.search_controller.shutdown_thread")
    @patch("ui.controllers.search_controller.SearchWorker")
    def test_stop_search_stops_worker_and_restores_button(self, mock_worker_cls, mock_shutdown_thread):
        parent = _make_parent_window()
        controller = SearchController(parent)
        worker = MagicMock()
        mock_worker_cls.return_value = worker

        controller.start_search("cat", True)
        controller.stop_search()

        mock_shutdown_thread.assert_called_once_with(
            worker, stop_first=True, allow_terminate=False, wait_ms=1500
        )
        self.assertIsNone(controller.worker)
        parent.set_search_enabled.assert_called_with(True)
        parent.search_page.lbl_status.setText.assert_called_with("Search stopped.")

    @patch("ui.controllers.search_controller.shutdown_thread")
    @patch("ui.controllers.search_controller.SearchWorker")
    def test_stop_search_without_active_worker_is_a_noop(self, mock_worker_cls, mock_shutdown_thread):
        parent = _make_parent_window()
        controller = SearchController(parent)

        controller.stop_search()

        mock_shutdown_thread.assert_not_called()
        parent.set_search_enabled.assert_called_with(True)
        parent.search_page.lbl_status.setText.assert_called_with("Search stopped.")

    @patch("src.services.search_preset_model.get_preset")
    def test_start_preset_search_uses_compose_search_path(self, mock_get_preset):
        parent = _make_parent_window()
        parent.apply_search_preset_to_ui = MagicMock()
        parent._start_compose_search = MagicMock()
        controller = SearchController(parent)
        preset = {"id": "p1", "query": "rain street", "fusion": {"text_weight": 0.5, "image_weight": 0.5}}
        mock_get_preset.return_value = preset

        controller.start_preset_search("p1")

        mock_get_preset.assert_called_once_with("p1")
        parent.apply_search_preset_to_ui.assert_called_once_with(preset)
        parent._start_compose_search.assert_called_once_with()

    def test_start_preset_search_skips_when_search_running(self):
        parent = _make_parent_window()
        parent.apply_search_preset_to_ui = MagicMock()
        parent._start_compose_search = MagicMock()
        controller = SearchController(parent)
        controller.worker = MagicMock()
        controller.worker.isRunning.return_value = True

        controller.start_preset_search("p1")

        parent.apply_search_preset_to_ui.assert_not_called()
        parent._start_compose_search.assert_not_called()
        parent.search_page.lbl_status.setText.assert_called()

    def test_clear_results_resets_table(self):
        parent = _make_parent_window()
        controller = SearchController(parent)
        controller.stop_thumbnail_loading = MagicMock()

        controller.clear_results()

        controller.stop_thumbnail_loading.assert_called_once()
        parent.search_page.result_view.clear.assert_called_once()

    def test_display_results_handles_empty_result(self):
        parent = _make_parent_window()
        parent.texts["search_empty_try_text_enhance"] = "Try Enhance"
        controller = SearchController(parent)
        controller.worker = MagicMock()
        controller.worker.config = MagicMock()
        controller.worker.config.search_kind = "text"
        controller.worker.config.is_text = True
        controller.worker.config.search_precision_mode = "fast"
        controller.worker.config.video_discovery_enabled = False
        controller._is_current_worker = MagicMock(return_value=True)

        with patch(
            "src.storage.lance_search_index.lance_search_is_ready",
            return_value=True,
        ), patch(
            "src.storage.config_store.get_local_model_asset_dirs",
            return_value={"base_dir": "x"},
        ), patch(
            "src.storage.config_store.get_text_search_enhance_enabled",
            return_value=False,
        ), patch(
            "src.storage.video_id_migration.legacy_npy_vectors_present",
            return_value=False,
        ):
            controller._display_results([])

        parent.search_page.result_view.clear.assert_called_once()
        parent.search_page.lbl_status.setText.assert_called_with("No results · Try Enhance")
        parent.search_page.result_view.set_empty_message.assert_called_with(
            "No results · Try Enhance"
        )

    def test_results_status_appends_deep_locate_hint_for_video_hits(self):
        from src.domain.search_hit import SearchHit

        parent = _make_parent_window()
        parent.texts["search_done"] = "Done {duration:.2f}s · {count}"
        parent.texts["search_done_deep_locate_hint"] = "Use Find shot"
        controller = SearchController(parent)
        controller.worker = MagicMock()
        controller._last_search_duration = 1.25
        hits = [SearchHit(0.0, 1.0, 0.9, "a.mp4", match_kind="video")]

        controller._update_results_status_text(hits, {"search_kind": "image"})

        parent.search_page.lbl_status.setText.assert_called_once_with(
            "Done 1.25s · 1 · Use Find shot"
        )

    def test_results_status_names_the_fetch_ceiling(self):
        from src.domain.search_hit import SearchHit

        parent = _make_parent_window()
        parent.texts["search_done"] = "Done {duration:.2f}s · {count}"
        parent.texts["search_window_cap_hint"] = "Reached the 10,000 limit"
        controller = SearchController(parent)
        controller.worker = MagicMock()
        controller._last_search_duration = 1.25
        controller._window_capped = True
        hits = [SearchHit(0.0, 1.0, 0.9, "a.mp4")]

        controller._update_results_status_text(hits, {"search_kind": "image"})

        parent.search_page.lbl_status.setText.assert_called_once_with(
            "Done 1.25s · 1 · Reached the 10,000 limit"
        )

    def test_results_status_names_the_end_of_the_index(self):
        from src.domain.search_hit import SearchHit

        parent = _make_parent_window()
        parent.texts["search_done"] = "Done {duration:.2f}s · {count}"
        parent.texts["search_window_end_hint"] = "End of the results"
        controller = SearchController(parent)
        controller.worker = MagicMock()
        controller._last_search_duration = 1.25
        controller._window_ended = True
        hits = [SearchHit(0.0, 1.0, -0.02, "a.mp4")]

        controller._update_results_status_text(hits, {"search_kind": "text"})

        parent.search_page.lbl_status.setText.assert_called_once_with(
            "Done 1.25s · 1 · End of the results"
        )

    def test_short_ceiling_page_that_still_adds_rows_says_the_list_ended(self):
        from src.domain.search_hit import SearchHit
        from src.storage.config_store import SEARCH_TOP_K_MAX

        parent = _make_parent_window()
        parent.texts["search_done"] = "Done {duration:.2f}s · {count}"
        parent.texts["search_window_end_hint"] = "End of the results"
        controller = SearchController(parent)
        controller.worker = MagicMock()
        controller._last_search_duration = 0.71
        controller._result_display_context = {"search_kind": "image"}
        controller._window_epoch = 0
        prior = [SearchHit(0.0, 1.0, 0.2, "a.mp4")]
        incoming = prior + [SearchHit(2.0, 3.0, 0.18, "b.mp4")]
        controller._source_hits = list(prior)
        controller._more_worker = MagicMock(
            window_epoch=0,
            window_limit=SEARCH_TOP_K_MAX,
            hit_vectors=None,
        )

        def _append(extra, vectors):
            controller._all_results = list(incoming)
            controller._update_results_status_text(
                incoming, {"search_kind": "image"}
            )

        with patch.object(controller, "sender", return_value=controller._more_worker), patch.object(
            controller, "_append_grouped_batch", side_effect=_append
        ), patch.object(controller, "_maybe_grow_window"):
            controller._on_window_ready(incoming)

        self.assertTrue(controller._window_ended)
        self.assertTrue(controller._window_exhausted)
        self.assertFalse(controller._window_capped)
        parent.search_page.lbl_status.setText.assert_called_with(
            "Done 0.71s · 2 · End of the results"
        )

    def test_precise_and_locate_lists_do_not_grow(self):
        from src.domain.search_hit import SearchHit
        from ui.workers import SearchConfig

        parent = _make_parent_window()
        controller = SearchController(parent)
        controller._source_hits = [SearchHit(1.0, 2.0, 0.9, "a.mp4")]

        controller._search_config = SearchConfig(
            query="shot.png",
            is_text=False,
            search_precision_mode="precise",
        )
        controller._arm_result_window()
        self.assertTrue(controller._window_exhausted)
        self.assertTrue(controller._window_ended)
        controller._maybe_grow_window()
        self.assertIsNone(controller._more_worker)

        controller._search_config = SearchConfig(
            query="shot.png",
            is_text=False,
            search_precision_mode="precise",
            preview_anchor_sec=12.0,
            scope_video_paths=["a.mp4"],
        )
        controller._window_exhausted = False
        controller._window_ended = False
        controller._arm_result_window()
        self.assertTrue(controller._window_exhausted)
        controller._maybe_grow_window()
        self.assertIsNone(controller._more_worker)

        controller._search_config = SearchConfig(
            query="girl",
            is_text=False,
            search_precision_mode="fast",
            video_discovery_enabled=True,
        )
        controller._arm_result_window()
        self.assertFalse(controller._window_exhausted)
        self.assertFalse(controller._window_ended)

    def test_unchanged_status_still_names_the_fetch_ceiling(self):
        parent = _make_parent_window()
        parent.search_page.lbl_status.text.return_value = "Done 1.25s · 118"
        parent.texts["search_window_cap_hint"] = "Reached the 10,000 limit"
        controller = SearchController(parent)

        controller._note_window_cap_on_status()

        parent.search_page.lbl_status.setText.assert_called_once_with(
            "Done 1.25s · 118 · Reached the 10,000 limit"
        )

    @patch("ui.controllers.search_controller.SearchWarmupWorker")
    def test_start_warmup_starts_once(self, mock_worker_cls):
        parent = _make_parent_window()
        controller = SearchController(parent)
        worker = MagicMock()
        mock_worker_cls.return_value = worker

        controller.start_warmup()
        controller.start_warmup()

        mock_worker_cls.assert_called_once_with()
        worker.start.assert_called_once()

    def test_finish_warmup_refreshes_runtime_backend_hint(self):
        parent = _make_parent_window()
        controller = SearchController(parent)
        controller.warmup_worker = MagicMock()

        controller._finish_warmup()

        self.assertIsNone(controller.warmup_worker)
        parent.push_inference_status.assert_called_once()

    def test_finish_warmup_prefers_clip_gate_on_real_window_type(self):
        from PySide6.QtCore import QObject

        class _Window(QObject):
            def __init__(self):
                super().__init__()
                self.clip_calls = 0
                self.runtime_calls = 0
                self.push_calls = 0

            def _on_clip_warmup_finished(self):
                self.clip_calls += 1

            def _on_runtime_warmup_finished(self):
                self.runtime_calls += 1

            def push_inference_status(self):
                self.push_calls += 1

        parent = _Window()
        controller = SearchController(parent)
        controller.warmup_worker = MagicMock()

        controller._finish_warmup()

        self.assertEqual(parent.clip_calls, 1)
        self.assertEqual(parent.runtime_calls, 0)
        self.assertEqual(parent.push_calls, 0)


class PreviewControllerTests(unittest.TestCase):
    @patch("ui.controllers.preview_controller.PreviewController.ensure_vlc_instance")
    @patch("ui.controllers.preview_controller.QTimer.singleShot")
    def test_start_warmup_starts_once(self, mock_single_shot, mock_ensure):
        parent = _make_parent_window()
        controller = PreviewController(parent)
        done = MagicMock()

        controller.start_warmup(on_done=done)
        controller.start_warmup(on_done=done)

        mock_single_shot.assert_called_once()
        args, _kwargs = mock_single_shot.call_args
        self.assertEqual(args[0], 0)
        args[1]()
        mock_ensure.assert_called_once_with()
        self.assertEqual(done.call_count, 2)

    @patch("ui.controllers.preview_controller.create_vlc_preview_instance", return_value=None)
    @patch("src.media.export_clip.resolve_base_clip_window", return_value=(27.0, 6.0))
    @patch("ui.controllers.preview_controller.VlcPreviewPlayer")
    def test_play_prefers_vlc_for_direct_preview(self, mock_vlc_cls, _mock_window, _mock_instance):
        parent = _make_parent_window()
        vlc_player = MagicMock()
        vlc_player.play.return_value = True
        mock_vlc_cls.return_value = vlc_player
        controller = PreviewController(parent)

        result = controller.play("D:/videos/clip.mp4", 30.0)

        self.assertTrue(result)
        mock_vlc_cls.assert_called_once_with(parent.video_widget)
        vlc_player.set_host_widget.assert_called_once_with(parent.video_widget, force=True)
        vlc_player.play.assert_called_once_with("D:/videos/clip.mp4", 27.0, stop_sec=33.0)
        parent.media_player.setSource.assert_called_once()
        parent.preview_surface_stack.setCurrentWidget.assert_called_with(parent.video_widget)

    @patch("ui.controllers.preview_controller.create_vlc_preview_instance", return_value=None)
    def test_stop_preview_covers_vlc_frame_with_placeholder(self, _mock_instance):
        parent = _make_parent_window()
        controller = PreviewController(parent)
        controller.vlc_player = MagicMock()
        controller.vlc_player.is_available.return_value = True

        controller.stop_preview(skip_telemetry=True)

        controller.vlc_player.clear_session.assert_called_once()
        parent.preview_surface_stack.setCurrentWidget.assert_called_with(
            parent.search_page.preview_placeholder
        )

    @patch("ui.controllers.preview_controller.create_vlc_preview_instance", return_value=None)
    def test_stop_preview_keeps_embedded_dialog_audio(self, _mock_instance):
        parent = _make_parent_window()
        parent._search_preview_embedded = True
        dialog_player = MagicMock()
        parent._preview_dialog = MagicMock()
        parent._preview_dialog.player = dialog_player
        controller = PreviewController(parent)
        controller.vlc_player = MagicMock()

        controller.stop_preview(skip_telemetry=True)

        parent.media_player.pause.assert_not_called()
        parent.media_player.setSource.assert_not_called()
        dialog_player.restore_audio.assert_called_once_with()

    @patch("src.media.export_clip.resolve_base_clip_window", return_value=(27.0, 6.0))
    @patch("ui.controllers.preview_controller.VlcPreviewPlayer")
    def test_play_http_uses_vlc_without_ffmpeg_fallback(self, mock_vlc_cls, _mock_window):
        parent = _make_parent_window()
        vlc_player = MagicMock()
        vlc_player.play.return_value = True
        mock_vlc_cls.return_value = vlc_player
        controller = PreviewController(parent)
        url = "http://192.168.1.2:18080/videos/lib1/a.mp4"

        result = controller.play(url, 30.0, end_sec=33.0)

        self.assertTrue(result)
        vlc_player.play.assert_called_once_with(url, 27.0, stop_sec=33.0)

    @patch("src.media.export_clip.preview_clip_cache_is_ready", return_value=False)
    @patch("src.media.export_clip.build_preview_cache_path", return_value="D:/cache/preview.mp4")
    @patch("src.media.export_clip.resolve_base_clip_window", return_value=(27.0, 6.0))
    @patch("ui.controllers.preview_controller.VlcPreviewPlayer")
    def test_play_falls_back_to_generated_clip_when_vlc_playback_fails(
        self,
        mock_vlc_cls,
        _mock_window,
        _mock_cache_path,
        _mock_cache_ready,
    ):
        parent = _make_parent_window()
        vlc_player = MagicMock()
        vlc_player.play.return_value = False
        mock_vlc_cls.return_value = vlc_player
        controller = PreviewController(parent)
        fake_worker = MagicMock()
        fake_worker.isRunning.return_value = False

        with patch(
            "ui.playback.preview_prepare_worker.PreviewPrepareWorker",
            return_value=fake_worker,
        ) as worker_cls:
            result = controller.play("D:/videos/clip.mp4", 30.0)

        self.assertTrue(result)
        worker_cls.assert_called_once()
        kwargs = worker_cls.call_args.kwargs
        self.assertEqual(kwargs.get("mode"), "clip")
        self.assertEqual(kwargs.get("cache_path"), "D:/cache/preview.mp4")
        fake_worker.start.assert_called_once()

    def test_stop_preview_clears_current_preview_context(self):
        parent = _make_parent_window()
        controller = PreviewController(parent)
        controller.vlc_player = MagicMock()
        controller.vlc_player.get_time.return_value = -1
        controller.vlc_player.is_available.return_value = False
        controller.current_preview_context = {
            "video_path": "D:/videos/clip.mp4",
            "start_sec": 1.0,
            "end_sec": 3.0,
        }
        controller.cleanup_previous_preview = MagicMock()

        controller.stop_preview()

        controller.vlc_player.clear_session.assert_called_once()
        parent.media_player.pause.assert_called_once()
        parent.media_player.setSource.assert_called_once()
        controller.cleanup_previous_preview.assert_called_once()
        self.assertIsNone(controller.current_preview_context)


class VlcPreviewPlayerTests(unittest.TestCase):
    def setUp(self):
        self._init_patcher = patch.object(VlcPreviewPlayer, "_initialize", lambda self: None)
        self._init_patcher.start()
        self.addCleanup(self._init_patcher.stop)

    def test_build_vlc_media_options_http_skips_start_time(self):
        from ui.playback.vlc_player import _build_vlc_media_options, normalize_http_media_url

        options = _build_vlc_media_options("http://host/videos/lib1/a.mp4", 64.0)
        self.assertIn(":network-caching=800", options)
        self.assertIn(":demux=avformat", options)
        self.assertTrue(all(not item.startswith(":start-time=") for item in options))
        self.assertTrue(all(not item.startswith(":http-caching=") for item in options))
        other = _build_vlc_media_options("http://host/videos/lib1/a.mkv", 64.0)
        self.assertNotIn(":demux=avformat", other)

        local = _build_vlc_media_options(r"D:\videos\a.mp4", 64.0)
        self.assertIn(":start-time=64.000", local)
        early = _build_vlc_media_options(r"D:\videos\a.mp4", 2.5)
        self.assertTrue(all(not item.startswith(":start-time=") for item in early))
        self.assertIn(
            "%5Bclip%5D.mp4",
            normalize_http_media_url("http://host/videos/lib1/[clip].mp4"),
        )

    def test_handle_timeout_pauses_instead_of_stopping(self):
        host = _make_host_widget()
        player = VlcPreviewPlayer(host)
        player._player = MagicMock()
        player._stop_at_ms = 33000
        player._player.get_time.return_value = 33001

        player._handle_timeout()

        player._player.set_time.assert_called_once_with(33000)
        player._player.set_pause.assert_called_once_with(1)

    def test_shutdown_detaches_and_releases_player(self):
        host = _make_host_widget()
        player = VlcPreviewPlayer(host)
        mock_player = MagicMock()
        mock_instance = MagicMock()
        player._player = mock_player
        player._instance = mock_instance

        player.shutdown()

        mock_player.audio_set_mute.assert_called_once_with(True)
        mock_player.stop.assert_called_once()
        mock_player.release.assert_called_once()
        mock_instance.release.assert_called_once()
        self.assertIsNone(player._player)
        self.assertIsNone(player._instance)
        self.assertTrue(player._released)
        # Detach happens after stop/clear, not before.
        if sys.platform == "win32":
            self.assertEqual(mock_player.set_hwnd.call_args_list[-1][0][0], 0)
        elif sys.platform == "darwin":
            self.assertEqual(mock_player.set_nsobject.call_args_list[-1][0][0], 0)
        else:
            self.assertEqual(mock_player.set_xwindow.call_args_list[-1][0][0], 0)

    def test_shutdown_with_shared_instance_does_not_release_instance(self):
        host = _make_host_widget()
        shared = MagicMock()
        shared.media_player_new.return_value = MagicMock()
        player = VlcPreviewPlayer(host, shared_instance=shared)
        mock_player = player._player
        player.shutdown()

        mock_player.audio_set_mute.assert_called_once_with(True)
        mock_player.stop.assert_called_once()
        mock_player.release.assert_called_once()
        shared.release.assert_not_called()
        self.assertIsNone(player._player)
        self.assertIsNone(player._instance)
        self.assertTrue(player._released)

    def test_stop_soft_pauses_without_clearing_media(self):
        # Avoid QTimer(host) construction; stub/real PySide6 mix breaks MagicMock parents.
        player = VlcPreviewPlayer.__new__(VlcPreviewPlayer)
        player._released = False
        player._timer = MagicMock()
        player._player = MagicMock()
        player._player.is_playing.return_value = True
        player._stop_at_ms = 1000
        player._locked_stop_at_ms = 1000
        player._pending_seek_ms = 0
        old_media = MagicMock()
        player._current_media = old_media

        player.stop()

        # Soft stop avoids native stop()/set_media(None) which hang/spawn D3D windows.
        player._player.stop.assert_not_called()
        player._player.set_media.assert_not_called()
        player._player.set_pause.assert_called_once_with(1)
        player._player.audio_set_mute.assert_called_once_with(True)
        old_media.release.assert_not_called()
        self.assertIs(player._current_media, old_media)

    def test_suspend_skips_mute_when_already_paused(self):
        player = VlcPreviewPlayer.__new__(VlcPreviewPlayer)
        player._released = False
        player._timer = MagicMock()
        player._player = MagicMock()
        player._player.is_playing.return_value = False
        player._stop_at_ms = -1
        player._locked_stop_at_ms = -1
        player._pending_seek_ms = None

        player.suspend()

        player._player.audio_set_mute.assert_not_called()
        player._player.set_pause.assert_called_once_with(1)

    def test_set_media_releases_previous_media(self):
        host = _make_host_widget()
        player = VlcPreviewPlayer(host)
        player._player = MagicMock()
        old_media = MagicMock()
        new_media = MagicMock()
        player._current_media = old_media

        player._set_media(new_media)

        player._player.set_media.assert_called_once_with(new_media)
        old_media.release.assert_called_once()
        self.assertIs(player._current_media, new_media)

    def test_rebind_output_window_sets_platform_handle(self):
        host = _make_host_widget()
        if hasattr(host, "winId") and not callable(getattr(type(host), "winId", None)):
            pass
        # Real QWidget.winId() is fine; stub host already returns 123. Override when possible.
        if _USE_PYSIDE_STUB:
            host.winId.return_value = 456
        player = VlcPreviewPlayer(host)
        player._player = MagicMock()
        player._released = False
        if not _USE_PYSIDE_STUB:
            player.host_widget = MagicMock()
            player.host_widget.winId.return_value = 456

        player.rebind_output_window()

        if sys.platform == "win32":
            player._player.set_hwnd.assert_called_once_with(456)
        elif sys.platform == "darwin":
            player._player.set_nsobject.assert_called_once_with(456)
        else:
            player._player.set_xwindow.assert_called_once_with(456)

    def test_rebind_skips_hidden_or_empty_host(self):
        player = VlcPreviewPlayer(_make_host_widget())
        player._player = MagicMock()
        player._released = False
        host = MagicMock()
        host.isVisible.return_value = False
        host.width.return_value = 0
        host.height.return_value = 0
        player.host_widget = host

        with patch("ui.playback.vlc_player.QTimer.singleShot") as mock_shot:
            player.rebind_output_window()

        player._player.set_hwnd.assert_not_called()
        player._player.set_nsobject.assert_not_called()
        player._player.set_xwindow.assert_not_called()
        mock_shot.assert_called_once()

    def test_rebind_retry_dies_after_newer_schedule(self):
        player = VlcPreviewPlayer(_make_host_widget())
        player._player = MagicMock()
        player._released = False
        host = MagicMock()
        host.isVisible.return_value = False
        host.width.return_value = 0
        host.height.return_value = 0
        player.host_widget = host

        callbacks = []

        def fake_shot(delay, fn):
            callbacks.append(fn)

        with patch("ui.playback.vlc_player.QTimer.singleShot", side_effect=fake_shot):
            player.rebind_output_window()  # arms a retry for the not-ready host
            stale_retry = callbacks[-1]
            player._schedule_rebind(delay_ms=80)  # supersedes: bumps generation
            stale_retry()  # stale retry fires late; must not bind

        player._player.set_hwnd.assert_not_called()
        player._player.set_nsobject.assert_not_called()
        player._player.set_xwindow.assert_not_called()

        # A retry armed by the newer schedule still binds once the host is ready.
        host.isVisible.return_value = True
        host.width.return_value = 640
        host.height.return_value = 360
        host.winId.return_value = 789
        fresh_retry = callbacks[-1]
        fresh_retry()
        if sys.platform == "win32":
            player._player.set_hwnd.assert_called_once_with(789)
        else:
            self.assertTrue(
                player._player.set_nsobject.called or player._player.set_xwindow.called
            )

    def test_rebind_skips_noop_same_handle_and_size(self):
        player = VlcPreviewPlayer(_make_host_widget())
        player._player = MagicMock()
        player._released = False
        host = MagicMock()
        host.isVisible.return_value = True
        host.width.return_value = 640
        host.height.return_value = 360
        host.winId.return_value = 789
        player.host_widget = host

        player.rebind_output_window()
        player.rebind_output_window()
        if sys.platform == "win32":
            player._player.set_hwnd.assert_called_once_with(789)
        else:
            total = (
                player._player.set_nsobject.call_count
                + player._player.set_xwindow.call_count
            )
            self.assertEqual(total, 1)

        host.width.return_value = 800
        player.rebind_output_window()
        if sys.platform == "win32":
            self.assertEqual(player._player.set_hwnd.call_count, 2)

        player._detach_output_window()
        host.width.return_value = 800
        player.rebind_output_window()
        if sys.platform == "win32":
            # detach itself is a set_hwnd(0) call; the rebind after it must
            # attach to the handle again instead of skipping.
            self.assertEqual(player._player.set_hwnd.call_count, 4)
            self.assertEqual(player._player.set_hwnd.call_args_list[-1][0][0], 789)

    def test_play_waits_until_host_is_visible(self):
        player = VlcPreviewPlayer(_make_host_widget())
        player._player = MagicMock()
        player._released = False
        host = MagicMock()
        host.isVisible.return_value = False
        host.width.return_value = 0
        host.height.return_value = 0
        player.host_widget = host

        with patch("ui.playback.vlc_player.QTimer.singleShot") as mock_shot:
            started = player.play("clip.mp4", 1.0, 2.0)

        self.assertTrue(started)
        player._player.play.assert_not_called()
        player._player.set_hwnd.assert_not_called()
        mock_shot.assert_called_once()
        self.assertEqual(player._queued_play[0], "clip.mp4")

    def test_resume_restarts_media_when_playback_has_reached_end(self):
        host = _make_host_widget()
        player = VlcPreviewPlayer(host)
        player._player = MagicMock()
        player._instance = MagicMock()
        player._session_active = True
        player._current_video_path = "D:/videos/clip.mp4"
        player._pending_seek_ms = 12000
        player.get_time = MagicMock(return_value=30000)
        player.get_length = MagicMock(return_value=30000)
        old_media = MagicMock()
        player._current_media = old_media
        new_media = MagicMock()
        player._instance.media_new.return_value = new_media
        player._player.play.return_value = 0

        result = player.resume()

        self.assertTrue(result)
        player._instance.media_new.assert_called_once_with("D:/videos/clip.mp4", ":start-time=12.000")
        player._player.set_media.assert_called_once_with(new_media)
        old_media.release.assert_called_once()
        self.assertIs(player._current_media, new_media)

    def test_resume_restarts_from_zero_when_playback_has_reached_end_without_seek(self):
        host = _make_host_widget()
        player = VlcPreviewPlayer(host)
        player._player = MagicMock()
        player._instance = MagicMock()
        player._session_active = True
        player._current_video_path = "D:/videos/clip.mp4"
        player._pending_seek_ms = None
        player.get_time = MagicMock(return_value=30000)
        player.get_length = MagicMock(return_value=30000)
        player._instance.media_new.return_value = "media"
        player._player.play.return_value = 0

        result = player.resume()

        self.assertTrue(result)
        player._instance.media_new.assert_called_once_with("D:/videos/clip.mp4")

    def test_resume_prioritizes_pending_seek_position(self):
        host = _make_host_widget()
        player = VlcPreviewPlayer(host)
        player._player = MagicMock()
        player._instance = MagicMock()
        player._session_active = True
        player._current_video_path = "D:/videos/clip.mp4"
        player._pending_seek_ms = 8000
        player.get_time = MagicMock(return_value=1000)
        player.get_length = MagicMock(return_value=30000)
        player._instance.media_new.return_value = "media"
        player._player.play.return_value = 0

        result = player.resume()

        self.assertTrue(result)
        # Mid-clip pending seek: apply set_time + play, do not recreate media.
        player._instance.media_new.assert_not_called()
        player._player.set_time.assert_called_once_with(8000)
        player._player.play.assert_called_once()


class PreviewDialogTests(unittest.TestCase):
    def setUp(self):
        self._init_patcher = patch.object(VlcPreviewPlayer, "_initialize", lambda self: None)
        self._init_patcher.start()
        self.addCleanup(self._init_patcher.stop)

    def test_expanded_chrome_slider_release_uses_known_duration(self):
        from ui.playback.expanded_preview_chrome import ExpandedPreviewChrome

        chrome = ExpandedPreviewChrome()
        chrome.apply_texts({"preview_dialog_pause": "Pause", "preview_dialog_play": "Play"})
        player = MagicMock()
        player.get_length.return_value = -1
        player.get_time.return_value = 0
        player.is_playing.return_value = False
        player.is_available.return_value = True
        chrome.bind_player(player)
        chrome.attach_clip("D:/videos/clip.mp4", 10.0, 16.0, suggested_sec=12.0)
        chrome._known_total_ms = 120000
        chrome.slider.setValue(500)
        chrome._on_slider_released()
        player.set_time.assert_called_once_with(60000, unlock=True)

    def test_expanded_chrome_stays_idle_until_a_clip_is_attached(self):
        from ui.playback.expanded_preview_chrome import ExpandedPreviewChrome

        chrome = ExpandedPreviewChrome()
        idle = (
            chrome.play_button,
            chrome.replay_button,
            chrome.maximize_button,
            chrome.slider,
            chrome.set_start_button,
            chrome.set_end_button,
            chrome.clear_segment_button,
            chrome.add_to_shot_list_button,
            chrome.frame_export_button,
            chrome.export_button,
        )
        self.assertTrue(all(not widget.isEnabled() for widget in idle))

        player = MagicMock()
        player.is_available.return_value = False
        chrome.bind_player(player)
        chrome.attach_clip("D:/videos/clip.mp4", 0.0, 1.0)
        self.assertTrue(chrome.play_button.isEnabled())
        self.assertTrue(chrome.replay_button.isEnabled())
        self.assertTrue(chrome.slider.isEnabled())
        self.assertTrue(chrome.add_to_shot_list_button.isEnabled())
        self.assertFalse(chrome.export_button.isEnabled())

    @patch("ui.playback.preview_dialog.QTimer.singleShot", side_effect=lambda *args: args[-1]())
    @patch("ui.playback.preview_dialog.VlcPreviewPlayer")
    def test_slider_release_uses_known_duration_when_vlc_length_is_unavailable(self, mock_vlc_cls, _mock_timer):
        parent = _make_preview_dialog_parent()
        player = MagicMock()
        player.play.return_value = True
        player.get_length.return_value = -1
        player.get_time.return_value = 0
        player.is_playing.return_value = False
        player.is_available.return_value = True
        mock_vlc_cls.return_value = player

        dialog = PreviewDialog(parent, "D:/videos/clip.mp4", 10.0, 16.0, {"preview_dialog_pause": "Pause"})
        dialog._known_total_ms = 120000
        dialog.slider.setValue(500)
        dialog._on_slider_released()

        player.set_time.assert_called_once_with(60000, unlock=True)

    @patch("ui.playback.preview_dialog.QTimer.singleShot", side_effect=lambda *args: args[-1]())
    @patch("ui.playback.preview_dialog.VlcPreviewPlayer")
    def test_sync_ui_holds_pending_seek_position_during_zero_time_flash(self, mock_vlc_cls, _mock_timer):
        parent = _make_preview_dialog_parent()
        player = MagicMock()
        player.play.return_value = True
        player.get_length.return_value = 120000
        player.get_time.return_value = 0
        player.is_playing.return_value = True
        player.is_available.return_value = True
        mock_vlc_cls.return_value = player

        dialog = PreviewDialog(parent, "D:/videos/clip.mp4", 10.0, 16.0, {"preview_dialog_pause": "Pause"})
        dialog._pending_ui_seek_ms = 8000

        dialog._sync_ui()

        self.assertEqual(dialog.slider.value(), int((8000 / 120000) * 1000))

    @patch("ui.playback.preview_dialog.QTimer.singleShot", side_effect=lambda *args: args[-1]())
    @patch("ui.playback.preview_dialog.VlcPreviewPlayer")
    def test_load_preview_reuses_player_without_full_teardown(self, mock_vlc_cls, _mock_timer):
        parent = _make_preview_dialog_parent()
        player = MagicMock()
        player.play.return_value = True
        player.get_length.return_value = 120000
        player.get_time.return_value = 0
        player.is_playing.return_value = False
        player.is_available.return_value = True
        mock_vlc_cls.return_value = player

        dialog = PreviewDialog(parent, "D:/videos/clip.mp4", 10.0, 16.0, {"preview_dialog_pause": "Pause"})
        self.assertIs(dialog.player, player)

        dialog.load_preview("D:/videos/other.mp4", 20.0, 26.0, suggested_sec=22.0)

        player.shutdown.assert_not_called()
        self.assertIs(dialog.player, player)
        self.assertEqual(player.play.call_count, 2)
        player.play.assert_called_with("D:/videos/other.mp4", 20.0, stop_sec=26.0)
        self.assertEqual(mock_vlc_cls.call_count, 1)
        player.suspend.assert_called()

    @patch("ui.playback.preview_dialog.QTimer.singleShot", side_effect=lambda *args: args[-1]())
    @patch("ui.playback.preview_dialog.VlcPreviewPlayer")
    def test_start_playback_skips_a_deleted_update_timer(self, mock_vlc_cls, _mock_timer):
        parent = _make_preview_dialog_parent()
        player = MagicMock()
        player.play.return_value = True
        player.get_length.return_value = 120000
        player.get_time.return_value = 0
        player.is_playing.return_value = False
        player.is_available.return_value = True
        mock_vlc_cls.return_value = player

        dialog = PreviewDialog(parent, "D:/videos/clip.mp4", 10.0, 16.0, {})
        dialog._closing = False
        dialog._close_requested = False
        timer = dialog.chrome.update_timer
        host = dialog.video_host

        def alive(obj, *, dead):
            return obj not in dead

        with patch("ui.playback.preview_dialog.qt_alive", side_effect=lambda obj: alive(obj, dead={timer})):
            dialog._start_playback()
        played = player.play.call_count
        self.assertGreaterEqual(played, 1)
        with patch("ui.playback.preview_dialog.qt_alive", side_effect=lambda obj: alive(obj, dead={host})):
            dialog._start_playback()
        self.assertEqual(player.play.call_count, played)

    @patch("ui.playback.preview_dialog.QTimer.singleShot", side_effect=lambda *args: args[-1]())
    @patch("ui.playback.preview_dialog.VlcPreviewPlayer")
    def test_exit_fullscreen_restores_the_window_height(self, mock_vlc_cls, _mock_timer):
        parent = _make_preview_dialog_parent()
        player = MagicMock()
        player.play.return_value = True
        player.get_length.return_value = 120000
        player.get_time.return_value = 0
        player.is_playing.return_value = False
        player.is_available.return_value = True
        mock_vlc_cls.return_value = player

        dialog = PreviewDialog(parent, "D:/videos/clip.mp4", 10.0, 16.0, {"preview_dialog_pause": "Pause"})

        class _Rect:
            def __init__(self, width, height):
                self._width = width
                self._height = height

            def isValid(self):
                return self._width > 0 and self._height > 0

            def isEmpty(self):
                return self._width <= 0 or self._height <= 0

            def width(self):
                return self._width

            def height(self):
                return self._height

        normal = _Rect(1000, 660)
        fullscreen = _Rect(1920, 1080)
        dialog._geometry = normal
        dialog.geometry = lambda: dialog._geometry
        state = {"full": False}
        applied = []

        def _set_geometry(geo):
            applied.append(geo)
            dialog._geometry = geo

        dialog.setGeometry = _set_geometry
        dialog.isFullScreen = lambda: state["full"]
        dialog.showFullScreen = lambda: state.update(full=True) or setattr(dialog, "_geometry", fullscreen)
        dialog.showNormal = lambda: state.update(full=False)

        dialog.enter_fullscreen()
        self.assertTrue(dialog.isFullScreen())
        self.assertEqual(dialog._geometry.height(), 1080)

        dialog._toggle_fullscreen()
        self.assertFalse(dialog.isFullScreen())
        self.assertEqual(applied[-1].height(), 660)
        self.assertEqual(applied[-1].width(), 1000)

    def test_shutdown_fast_skips_blocking_stop_and_release(self):
        host = _make_host_widget()
        player = VlcPreviewPlayer(host)
        mock_player = MagicMock()
        mock_instance = MagicMock()
        player._player = mock_player
        player._instance = mock_instance
        player._owns_instance = True

        player.shutdown(fast=True)

        mock_player.stop.assert_not_called()
        mock_player.release.assert_not_called()
        mock_instance.release.assert_not_called()
        mock_player.audio_set_mute.assert_called_once_with(True)
        mock_player.set_media.assert_called_with(None)
        self.assertTrue(player._released)
        self.assertIsNone(player._player)

    @patch("ui.playback.vlc_player.QTimer.singleShot", side_effect=lambda _ms, fn: fn())
    def test_play_same_file_seeks_without_media_new(self, _mock_timer):
        host = _make_host_widget()
        host.resize(320, 180)
        host.show()
        self.addCleanup(host.close)
        player = VlcPreviewPlayer(host)
        mock_mp = MagicMock()
        mock_mp.play.return_value = 0
        mock_mp.get_time.return_value = 40000
        mock_mp.get_length.return_value = 120000
        mock_mp.is_playing.return_value = True
        mock_instance = MagicMock()
        mock_instance.media_new.return_value = MagicMock()
        player._player = mock_mp
        player._instance = mock_instance
        player._owns_instance = False

        self.assertTrue(player.play("D:/videos/clip.mp4", 10.0, stop_sec=16.0))
        self.assertEqual(mock_instance.media_new.call_count, 1)

        mock_instance.media_new.reset_mock()
        mock_mp.set_time.reset_mock()
        self.assertTrue(player.play("D:/videos/clip.mp4", 40.0, stop_sec=46.0))
        mock_instance.media_new.assert_not_called()
        mock_mp.set_time.assert_called()

    @patch("ui.playback.vlc_player.QTimer.singleShot", side_effect=lambda _ms, fn: fn())
    def test_play_same_file_reloads_when_seek_is_before_start_time(self, _mock_timer):
        host = _make_host_widget()
        host.resize(320, 180)
        host.show()
        self.addCleanup(host.close)
        player = VlcPreviewPlayer(host)
        mock_mp = MagicMock()
        mock_mp.play.return_value = 0
        mock_instance = MagicMock()
        mock_instance.media_new.return_value = MagicMock()
        player._player = mock_mp
        player._instance = mock_instance
        player._owns_instance = False

        self.assertTrue(player.play("D:/videos/clip.mp4", 40.0, stop_sec=46.0))
        mock_instance.media_new.reset_mock()
        self.assertTrue(player.play("D:/videos/clip.mp4", 5.0, stop_sec=11.0))
        mock_instance.media_new.assert_called_once()


if __name__ == "__main__":
    unittest.main()
