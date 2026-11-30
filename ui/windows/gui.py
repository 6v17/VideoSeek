from collections import deque

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeySequence, QShortcut, QWheelEvent
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.app.config import (
    get_app_version,
    load_config,
)
from src.app.i18n import get_texts
from src.app.logging_utils import get_logger
from src.app.plugins import get_registry, resolve_nav_page_order
from src.services.about_service import get_local_about_payload
from src.services.notice_service import get_local_notice_payload
from src.services.version_service import get_local_version_status
from ui.controllers.app_meta_controller import AppMetaController
from ui.widgets.components import (
    NavigationSidebar,
)
from ui.widgets.scaffold import TopBar, make_runtime_inline_tip
from ui.controllers.indexing_controller import IndexingController
from ui.controllers.understanding_controller import UnderstandingController
from ui.widgets.layout import WINDOW_SIZES, apply_window_size
from ui.widgets.preview_panel import scroll_ancestor_vertically as _scroll_ancestor_vertically
from ui.controllers.agent_api_controller import AgentApiController
from ui.controllers.team_mode_controller import TeamModeController
from ui.controllers.mobile_bridge_controller import MobileBridgeController
from ui.controllers.preview_controller import PreviewController
from ui.controllers.runtime_resource_controller import RuntimeResourceController
from ui.controllers.search_controller import SearchController
from ui.controllers.theme_manager import ThemeManager
from ui.windows.gui_settings import SettingsGuiMixin
from ui.windows.gui_preview import PreviewGuiMixin
from ui.windows.gui_preview_surface import PreviewSurfaceGuiMixin
from ui.windows.gui_sidebar import SidebarGuiMixin
from ui.windows.gui_startup_finish import StartupFinishGuiMixin
from ui.windows.gui_library_indexing import LibraryIndexingGuiMixin
from ui.windows.gui_understanding import UnderstandingGuiMixin
from ui.windows.gui_understanding_asr import UnderstandingAsrGuiMixin
from ui.windows.gui_understanding_llm import UnderstandingLlmGuiMixin
from ui.windows.gui_runtime import RuntimeGuiMixin
from ui.windows.gui_model_packages import ModelPackagesGuiMixin
from ui.windows.gui_ui_state import AppUiStateMixin
from ui.windows.gui_tray import TrayGuiMixin
from ui.windows.gui_startup_migration import StartupMigrationGuiMixin
from ui.windows.gui_startup_notices import StartupNoticesGuiMixin
from ui.windows.gui_search_scope import SearchScopeGuiMixin
from ui.windows.gui_search_presets import SearchPresetsGuiMixin
from ui.windows.gui_search_panel_state import SearchPanelStateMixin
from ui.windows.gui_search_actions import SearchActionsGuiMixin
from ui.windows.gui_search_chrome import SearchChromeGuiMixin
from ui.windows.gui_shell_links import ShellLinksGuiMixin
from ui.windows.gui_navigation import NavigationGuiMixin
from ui.windows.gui_theme_language import ThemeLanguageGuiMixin
from ui.windows.gui_messages import MessageDialogsGuiMixin
from ui.windows.gui_shot_list import ShotListGuiMixin
from ui.windows.gui_apply_texts import ApplyTextsGuiMixin

_startup_logger = get_logger("gui.startup")


class MainWindow(
    QMainWindow,
    StartupMigrationGuiMixin,
    StartupNoticesGuiMixin,
    TrayGuiMixin,
    ApplyTextsGuiMixin,
    SettingsGuiMixin,
    PreviewGuiMixin,
    PreviewSurfaceGuiMixin,
    SidebarGuiMixin,
    StartupFinishGuiMixin,
    LibraryIndexingGuiMixin,
    UnderstandingGuiMixin,
    UnderstandingLlmGuiMixin,
    UnderstandingAsrGuiMixin,
    RuntimeGuiMixin,
    AppUiStateMixin,
    ModelPackagesGuiMixin,
    SearchScopeGuiMixin,
    SearchPresetsGuiMixin,
    SearchPanelStateMixin,
    SearchActionsGuiMixin,
    SearchChromeGuiMixin,
    ShellLinksGuiMixin,
    NavigationGuiMixin,
    ThemeLanguageGuiMixin,
    MessageDialogsGuiMixin,
    ShotListGuiMixin,
):
    """Sidebar / stacked widget order: local search → library → gallery → evidence → settings.

    Optional plugins may insert pages (e.g. after understanding) via ``src.app.plugins``.
    """

    _BUILTIN_NAV_PAGE_ORDER = ("search", "library", "dialogue", "gallery", "understanding", "settings")

    def __init__(self):
        super().__init__()
        self._init_startup_migration_state()
        self.startup_cancelled = False
        self._close_when_indexing_stops = False
        self.current_img_path = None
        self.notice_payload = None
        self.about_payload = None
        self._startup_complete = False
        self._update_notice_auto_show_pending = False
        self._runtime_warmup_ready = False
        self._warmup_ready_callbacks = []
        self._warmup_started_bundle = False
        self._clip_warmup_done = False
        self._vlc_warmup_done = False
        self._defer_runtime_warmup = False
        self._preview_dialog_cooldown_until = 0.0
        self._preview_dialog_opening = False
        self._preview_export_queue = deque()
        self._preview_export_active = {}
        self._preview_export_seq = 0
        self._preview_export_tasks = []
        self._local_vector_detail_worker = None
        self._model_package_import_worker = None
        self._ffmpeg_imported_with_package = False
        self._settings_dirty = False
        self._settings_loading = False
        self._settings_dirty_tracking_bound = False
        self._last_index_issues = []
        self._last_index_issue_target = None
        self._search_indexing_notice_effect = None
        self._search_indexing_notice_animation = None
        self._plugin_page_widgets = {}
        self._plugin_page_specs = {}
        self._nav_page_order = resolve_nav_page_order(self._BUILTIN_NAV_PAGE_ORDER)
        cfg = load_config()
        self._debug_tools_enabled = bool(cfg.get("show_debug_test_buttons", False))
        self.is_dark_mode = cfg.get("theme", "dark") == "dark"
        self.language = cfg.get("language", "zh")
        self.texts = get_texts(self.language)
        self.version_info = get_local_version_status(self.language)
        self.notice_payload = get_local_notice_payload(self.language)
        self.about_payload = get_local_about_payload(self.language)

        self.init_ui()
        self._init_plugin_features()
        self.theme_manager = ThemeManager(self)
        self.app_meta_controller = AppMetaController(self)
        self.app_meta_controller.version_ready.connect(self._update_version_info)
        self.app_meta_controller.notice_ready.connect(self._update_notice_payload)
        self.app_meta_controller.about_ready.connect(self._update_about_payload)
        self.indexing_controller = IndexingController(self)
        self.indexing_controller.status_changed.connect(self._update_indexing_progress)
        self.indexing_controller.runtime_status_changed.connect(self.push_inference_status)
        self.indexing_controller.error_occurred.connect(self._handle_indexing_error)
        self.indexing_controller.finished.connect(self._finish_indexing)
        self.indexing_controller.register_progress.connect(self._update_library_register_progress)
        self.indexing_controller.register_error.connect(self._handle_library_register_error)
        self.indexing_controller.register_finished.connect(self._finish_library_register)
        self.dialogue_index_worker = None
        self.understanding_controller = UnderstandingController(self)
        self.understanding_controller.status_changed.connect(self._update_understanding_progress)
        self.understanding_controller.error_occurred.connect(self._handle_understanding_error)
        self.understanding_controller.chunk_completed.connect(self._handle_understanding_chunk_completed)
        self.understanding_controller.video_started.connect(self._on_understanding_batch_video_started)
        self.understanding_controller.finished.connect(self._finish_understanding_generation)
        self.preview_controller = PreviewController(self)
        self.search_controller = SearchController(self)
        self.search_page.search_collapsed_changed.connect(self._on_search_card_collapsed)
        self.search_page.preview_collapsed_changed.connect(self._on_preview_card_collapsed)
        self.search_page.results_scale_settled.connect(self._on_results_display_scale_settled)
        self._apply_results_view_mode_from_config()
        self._apply_search_chrome_from_config()
        self._init_search_presets_ui()
        self._init_shot_list_ui()
        self.mobile_bridge_controller = MobileBridgeController(self)
        self.mobile_bridge_controller.status_changed.connect(self._handle_mobile_bridge_status_changed)
        self.agent_api_controller = AgentApiController(self)
        self.team_mode_controller = TeamModeController(self)
        self.runtime_resource_controller = RuntimeResourceController(self)
        self.runtime_resource_controller.startup_cancelled.connect(self._handle_runtime_resource_exit)
        self.runtime_resource_controller.resources_ready.connect(self._finish_runtime_resource_download)
        self.runtime_resource_controller.status_changed.connect(self.push_resources_status)
        self._init_ui_state()
        self.media_player = QMediaPlayer()
        self.audio_output = QAudioOutput()
        self.audio_output.setVolume(1.0)
        self.media_player.setAudioOutput(self.audio_output)
        self.media_player.setVideoOutput(self.video_widget)
        self._sync_docked_native_surfaces()
        self._update_preview_action_button_styles()
        self._init_system_tray()
        self.apply_texts()
        self._bind_settings_dirty_tracking()
        self.load_settings_values()
        # Do not force image_search_mode after load — persisted frame / video_discovery /
        # chunk / precise must survive restart. New installs already default to frame.
        if hasattr(self, "_refresh_search_panel_state"):
            self._refresh_search_panel_state()
        self._set_settings_dirty(False)
        self.check_runtime_resources(show_dialog=False)
        if self.startup_cancelled:
            self.search_controller.shutdown()
            self.preview_controller.shutdown()
            return
        self.theme_manager.bind_screen()
        self.apply_theme()

    def init_ui(self):
        self.setWindowTitle(f"VideoSeek v{get_app_version()}")
        apply_window_size(
            self,
            WINDOW_SIZES["main"]["preferred"],
            WINDOW_SIZES["main"]["minimum"],
            WINDOW_SIZES["main"]["screen_margin"],
        )

        central = QWidget()
        central.setObjectName("AppRoot")
        self.setCentralWidget(central)
        self._app_root = central
        central.installEventFilter(self)

        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        body = QWidget()
        body.setObjectName("AppBody")
        root_layout.addWidget(body, 1)
        main_layout = QHBoxLayout(body)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.sidebar = NavigationSidebar()
        self.sidebar.collapse_requested.connect(lambda: self._set_sidebar_hidden(True))
        main_layout.addWidget(self.sidebar)
        self._sidebar_hidden = False
        self.btn_sidebar_restore = QToolButton(central)
        self.btn_sidebar_restore.setObjectName("SidebarIconButton")
        self.btn_sidebar_restore.setText("»")
        self.btn_sidebar_restore.setToolTip("显示侧边栏 (Ctrl+B)")
        self.btn_sidebar_restore.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sidebar_restore.setFixedSize(28, 28)
        self.btn_sidebar_restore.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.btn_sidebar_restore.clicked.connect(lambda: self._set_sidebar_hidden(False))
        self.btn_sidebar_restore.hide()
        self._sidebar_shortcut = QShortcut(QKeySequence("Ctrl+B"), self)
        self._sidebar_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._sidebar_shortcut.activated.connect(self._toggle_sidebar)

        content_column = QWidget()
        content_column.setObjectName("ContentColumn")
        column_layout = QVBoxLayout(content_column)
        column_layout.setContentsMargins(0, 0, 0, 0)
        column_layout.setSpacing(0)
        self.top_bar = TopBar()
        column_layout.addWidget(self.top_bar)
        self.runtime_banner, self.runtime_banner_text, self.runtime_banner_action = (
            make_runtime_inline_tip(self.top_bar)
        )
        self.top_bar.place_status_tip(self.runtime_banner)

        self._build_content_pages(main_layout, column_layout, content_column)
        self._install_docked_preview_surface()

        self.result_table = self.search_page.result_table
        self.result_table.doubleClicked.connect(self._open_result_table_preview)

        self._wire_shell_commands()
        self._wire_search_page()
        self._wire_library_page()
        self._wire_understanding_page()
        self._wire_settings_page()

        self.setAcceptDrops(True)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self.runtime_banner_action.clicked.connect(self._on_runtime_banner_action)

    def _build_scroll_page(self, page_widget, *, pin_to_viewport: bool = False):
        scroll = QScrollArea()
        scroll.setObjectName("PageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # Reserve the vertical scrollbar gutter so first open does not shrink
        # content width when AsNeeded suddenly shows a bar.
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        # Focused children (buttons/tables) must not yank the viewport.
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setWidget(page_widget)
        if pin_to_viewport:
            # Player + results share this viewport. The page must not grow a
            # second scrollbar that scrolls the player off the results.
            self._pinned_scroll_viewport = scroll.viewport()
            self._pinned_scroll_page = page_widget
            scroll.viewport().installEventFilter(self)
        return scroll

    def eventFilter(self, watched, event):  # noqa: N802
        if event.type() == QEvent.Type.Resize and watched is getattr(self, "_app_root", None):
            self._place_sidebar_restore()
        if watched is getattr(self, "video_widget", None) and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Show,
            QEvent.Type.Move,
        ):
            stack = getattr(self, "preview_surface_stack", None)
            if stack is None or stack.currentWidget() is not watched:
                if event.type() != QEvent.Type.Resize or watched.width() > 2 or watched.height() > 2:
                    self._park_qt_video_surface()
        if (
            event.type() == QEvent.Type.Resize
            and watched is getattr(self, "_pinned_scroll_viewport", None)
        ):
            self._queue_pinned_page_height(int(watched.height()))
        if event.type() == QEvent.Type.KeyPress:
            from PySide6.QtGui import QKeySequence

            if event.matches(QKeySequence.StandardKey.Paste) and self._try_paste_clipboard_image():
                return True
        if event.type() == QEvent.Type.Wheel and isinstance(event, QWheelEvent):
            if watched in (
                getattr(self, "video_widget", None),
                getattr(self, "preview_video_host", None),
            ) or watched is getattr(
                getattr(self, "search_page", None), "btn_manage_presets", None
            ):
                # Native video surface / focused buttons would otherwise swallow page scrolling.
                if _scroll_ancestor_vertically(watched, event):
                    return True
                event.ignore()
                return False
        return super().eventFilter(watched, event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            dropped_path = urls[0].toLocalFile()
            self.upload_file_path(dropped_path)

    def closeEvent(self, event):
        if self._preview_export_active or self._preview_export_queue:
            cancelled = self._cancel_all_preview_exports()
            if not cancelled:
                self.search_page.lbl_status.setText(
                    self.texts.get("preview_dialog_export_running", "Clip export is still running. Please wait.")
                )
                event.ignore()
                return
        if (
            (
                self.indexing_controller.is_running()
                or (
                    getattr(self, "understanding_controller", None)
                    and self.understanding_controller.is_running()
                )
                or (
                    hasattr(self, "understanding_side_workers_busy")
                    and self.understanding_side_workers_busy()
                )
                or any(feature.is_busy(self) for feature in get_registry().features)
            )
            and not self._force_application_quit
        ):
            if self._handle_indexing_window_close(event):
                return
        if self._try_minimize_to_tray_on_close(event):
            return
        self._shutdown_application(event)
