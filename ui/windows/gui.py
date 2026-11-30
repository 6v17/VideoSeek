import time
from collections import deque

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut, QWheelEvent
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.app.config import (
    get_app_version,
    load_config,
    pop_migration_notice,
    pop_startup_migration_summary,
    save_config,
)
from src.app.i18n import get_texts
from src.app.logging_utils import get_logger
from src.app.plugins import get_registry, resolve_nav_page_order
from src.services.about_service import get_local_about_payload
from src.services.donate_service import get_donate_payload
from src.services.library_service import (
    list_partial_libraries,
)
from src.services.notice_service import get_local_notice_payload
from src.utils import (
    sync_ffmpeg_path_to_config,
    sync_model_dir_to_config,
)
from src.services.version_service import get_local_version_status
from ui.controllers.app_meta_controller import AppMetaController
from ui.controllers.image_gallery_controller import ImageGalleryController
from ui.widgets.components import (
    LibraryPage,
    NavigationSidebar,
    SearchPage,
)
from ui.widgets.dialogue_library_page import DialogueLibraryPage
from ui.widgets.image_gallery_page import ImageGalleryPage
from ui.widgets.understanding_page import UnderstandingEvidencePage
from ui.widgets.settings import SettingsPage
from ui.widgets.scaffold import TopBar, make_runtime_inline_tip
from ui.dialogs import AboutDialog, AppMessageDialog, DonateDialog
from ui.dialogs.html_links import open_html_link
from ui.widgets.sidebar_icons import (
    bilibili_toolbar_icon,
    donate_toolbar_icon,
    github_toolbar_icon,
    help_toolbar_icon,
    qq_toolbar_icon,
    theme_toolbar_icon,
    sidebar_toolbar_icon_size,
)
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

        self.content = QWidget()
        self.content.setObjectName("ContentArea")
        content_layout = QVBoxLayout(self.content)
        content_layout.setContentsMargins(12, 12, 12, 12)
        content_layout.setSpacing(8)

        self.pages = QStackedWidget()
        self.search_page = SearchPage()
        self.library_page = LibraryPage()
        self.dialogue_page = DialogueLibraryPage()
        self._alias_dialogue_library_widgets()
        self.gallery_page = ImageGalleryPage()
        self.understanding_page = UnderstandingEvidencePage()
        self.understanding_services_dialog = self.understanding_page.services_panel
        self.settings_page = SettingsPage()
        self._plugin_page_widgets = {}
        self._plugin_page_specs = {}
        registry = get_registry()
        self._nav_page_order = resolve_nav_page_order(self._BUILTIN_NAV_PAGE_ORDER, registry)
        for spec in registry.pages:
            widget = spec.factory()
            self._plugin_page_widgets[spec.page_id] = widget
            self._plugin_page_specs[spec.page_id] = spec
            setattr(self, f"{spec.page_id}_page", widget)
            label = self.texts.get(spec.label_key, spec.page_id)
            button = self.sidebar.register_nav_page(
                spec.page_id,
                label,
                insert_after=spec.insert_after,
            )
            button.clicked.connect(lambda _checked=False, name=spec.page_id: self.switch_page(name))
        self.refresh_plugin_nav_visibility()

        builtin_widgets = {
            "search": lambda: self._build_scroll_page(self.search_page, pin_to_viewport=True),
            "library": lambda: self._build_scroll_page(self.library_page),
            "dialogue": lambda: self._build_scroll_page(self.dialogue_page),
            "gallery": lambda: self._build_scroll_page(self.gallery_page),
            "understanding": lambda: self._build_scroll_page(self.understanding_page),
            "settings": lambda: self.settings_page,
        }
        for page_id in self._nav_page_order:
            if page_id in builtin_widgets:
                self.pages.addWidget(builtin_widgets[page_id]())
                continue
            widget = self._plugin_page_widgets.get(page_id)
            if widget is None:
                continue
            spec = self._plugin_page_specs.get(page_id)
            if spec is None or spec.scrollable:
                self.pages.addWidget(self._build_scroll_page(widget))
            else:
                self.pages.addWidget(widget)
        content_layout.addWidget(self.pages)
        column_layout.addWidget(self.content, 1)
        main_layout.addWidget(content_column, 1)

        self.search_page.preview_placeholder.setMinimumHeight(0)
        self.search_page.preview_placeholder.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        # Kept off the preview tree. A native QVideoWidget parented to the top-level
        # window paints a stale second copy of the transport over the VLC picture.
        self._qt_video_parking = QWidget(self)
        self._qt_video_parking.setFixedSize(1, 1)
        self._qt_video_parking.move(-40, -40)
        self._qt_video_parking.hide()
        self.video_widget = QVideoWidget(self._qt_video_parking)
        self.video_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.video_widget.setAttribute(Qt.WA_NativeWindow, True)
        # QVideoWidget is nested under QScrollArea / #PanelCard; without this, Qt may
        # promote ancestors to QWidgetWindow and log: "must be a top level window."
        dont_native_ancestors = getattr(
            Qt.WidgetAttribute, "WA_DontCreateNativeAncestors", None
        )
        if dont_native_ancestors is not None:
            self.video_widget.setAttribute(dont_native_ancestors, True)
        dont_show = getattr(Qt.WidgetAttribute, "WA_DontShowOnScreen", None)
        if dont_show is not None:
            self.video_widget.setAttribute(dont_show, True)
        self.video_widget.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.video_widget.installEventFilter(self)
        from ui.playback.preview_dialog import _PreviewVideoHost

        # Same host as the large preview. QVideoWidget's native window covers the
        # transport buttons that sit under the picture.
        self.preview_video_host = _PreviewVideoHost(self.search_page.preview_host)
        self.preview_video_host.setObjectName("PreviewVideoSurface")
        self.preview_video_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.preview_video_host.installEventFilter(self)
        self.search_page.btn_manage_presets.installEventFilter(self)
        self.preview_surface_stack = QStackedWidget(self.search_page.preview_host)
        self.preview_surface_stack.setFrameShape(QFrame.Shape.NoFrame)
        self.search_page.preview_host_layout.removeWidget(self.search_page.preview_placeholder)
        self.preview_surface_stack.addWidget(self.search_page.preview_placeholder)
        self.preview_surface_stack.addWidget(self.preview_video_host)
        self.search_page.preview_host_layout.addWidget(self.preview_surface_stack, 1)
        self.preview_surface_stack.setCurrentWidget(self.search_page.preview_placeholder)
        self.preview_surface_stack.currentChanged.connect(lambda _index: self._sync_docked_native_surfaces())
        self._sync_docked_native_surfaces()

        self.result_table = self.search_page.result_table
        self.result_table.doubleClicked.connect(self._open_result_table_preview)

        self.sidebar.btn_page_search.clicked.connect(lambda: self.switch_page("search"))
        self.sidebar.btn_page_library.clicked.connect(lambda: self.switch_page("library"))
        self.sidebar.btn_page_dialogue.clicked.connect(lambda: self.switch_page("dialogue"))
        self.sidebar.btn_page_gallery.clicked.connect(lambda: self.switch_page("gallery"))
        self.sidebar.btn_page_understanding.clicked.connect(lambda: self.switch_page("understanding"))
        self.image_gallery_controller = ImageGalleryController(self)
        self.sidebar.btn_page_settings.clicked.connect(lambda: self.switch_page("settings"))
        self.top_bar.btn_theme.clicked.connect(self.toggle_theme)
        self.top_bar.btn_github.clicked.connect(self.open_github)
        self.top_bar.btn_help.clicked.connect(self.show_about)
        self.sidebar.btn_donate.clicked.connect(self.show_donate)
        self.sidebar.btn_bilibili.clicked.connect(self.open_bilibili)
        self.sidebar.btn_qq.clicked.connect(self.open_qq)
        self.sidebar.btn_language.clicked.connect(self.toggle_language)
        self.sidebar.btn_about.clicked.connect(self.show_about)
        self.sidebar.btn_notice.clicked.connect(self.show_notice)

        self.search_page.btn_search.clicked.connect(self.start_search)
        if hasattr(self.search_page, "result_view"):
            self.search_page.result_view.example_clicked.connect(self._run_search_example)
        self.search_page.btn_save_preset.clicked.connect(self.save_compose_as_preset)
        self.search_page.btn_clear.clicked.connect(self.clear_all_content)
        self.search_page._results_view_group.idClicked.connect(self._on_results_view_mode_clicked)
        self.search_page.search_scope_select.editor_requested.connect(self.open_search_scope_editor)
        self.search_page.btn_skip_edges.editor_requested.connect(self.open_skip_edges_dialog)
        self.settings_page.btn_mobile_toggle.clicked.connect(self.toggle_mobile_bridge)
        self.settings_page.btn_mobile_qr.clicked.connect(self.show_mobile_bridge_qr)
        self.search_page.btn_export_tasks.clicked.connect(self.show_preview_export_tasks)
        self.search_page.btn_preview_export_tasks.clicked.connect(self.show_preview_export_tasks)
        self.search_page.search_mode.currentIndexChanged.connect(self._on_search_mode_changed)
        if hasattr(self.search_page, "text_search_enhance"):
            self.search_page.text_search_enhance.currentIndexChanged.connect(
                self._on_text_search_enhance_changed
            )
        self.search_page.image_search_mode.currentIndexChanged.connect(self._on_image_search_mode_changed)
        self.search_page.score_input.valueChanged.connect(self._on_search_score_threshold_changed)
        self.search_page.score_input.sliderReleased.connect(
            lambda: self._on_search_score_threshold_changed(self.search_page.score_input.value())
        )
        if hasattr(self.search_page, "result_grouping"):
            self.search_page.result_grouping.currentIndexChanged.connect(self._on_result_grouping_changed)
        self._load_search_score_thresholds()
        if hasattr(self.search_page, "dialogue_search_mode"):
            self.search_page.dialogue_search_mode.currentIndexChanged.connect(
                self._on_dialogue_search_mode_changed
            )
        # Do not rebuild scope/library details on every keystroke.
        self.search_page.text_search.textChanged.connect(
            lambda *_: self._refresh_search_panel_state(refresh_scope=False)
        )
        if hasattr(self.search_page.search_panel, "tags_form"):
            panel = self.search_page.search_panel
            panel.tags_form.filter_changed.connect(self._on_tags_query_changed)
            panel.tags_form.selection_changed.connect(self._on_tag_selection_changed)
            panel.tags_form.activate_search.connect(self._on_tag_search_activate)
            panel.tag_suggest_chosen.connect(self._on_tag_suggest_chosen)
        elif hasattr(self.search_page.search_panel, "tags_search"):
            tags_edit = self.search_page.search_panel.tags_search
            tags_edit.textChanged.connect(self._on_tags_query_changed)
        self.search_page.search_query_tabs.currentChanged.connect(self._on_search_query_tab_changed)
        self.search_page.img_label.mousePressEvent = lambda e: self.upload_file()
        if hasattr(self.search_page.img_label, "image_clear_requested"):
            self.search_page.img_label.image_clear_requested.connect(self.clear_image_query)
        self._init_search_scope_state()

        self.library_page.btn_add_lib.clicked.connect(self.select_video_folder)
        self.library_page.btn_remove_lib.clicked.connect(self.remove_selected_libraries)
        self.dialogue_page.btn_add_lib.clicked.connect(self.select_video_folder)
        self.dialogue_page.btn_remove_lib.clicked.connect(self.remove_selected_libraries)
        self.library_page.btn_remove_selected_videos.clicked.connect(
            self.remove_selected_library_videos
        )
        self.library_page.btn_sync_db.clicked.connect(
            lambda: self.start_update_index(checked_only=True)
        )
        self.library_page.btn_refresh_visual_library.clicked.connect(
            self.refresh_selected_visual_libraries
        )
        self.library_page.btn_build_dialogue_index.clicked.connect(self.start_dialogue_index)
        self.library_page.btn_reembed_dialogue.clicked.connect(self.start_dialogue_reembed)
        self.library_page.btn_clear_dialogue.clicked.connect(self.clear_selected_dialogue_transcripts)
        self.library_page.btn_refresh_dialogue_library.clicked.connect(
            self.refresh_selected_subtitle_libraries
        )
        self.library_page.btn_import_subtitle_srt.clicked.connect(self.import_subtitle_srt)
        self.library_page.btn_export_dialogue.clicked.connect(self.export_dialogue_library)
        self.library_page.input_subtitle_sample_interval.editingFinished.connect(
            self._on_subtitle_sample_interval_changed
        )
        self.library_page.input_subtitle_sample_strategy.currentIndexChanged.connect(
            self._on_subtitle_sample_strategy_changed
        )
        self.library_page.input_subtitle_ocr_batch.editingFinished.connect(
            self._on_subtitle_ocr_batch_changed
        )
        self.library_page.input_subtitle_ocr_batch.valueChanged.connect(
            self._on_subtitle_ocr_batch_changed
        )
        self.library_page.btn_stop_dialogue_index.clicked.connect(self.stop_update_index)
        self.library_page.btn_stop_index.clicked.connect(self.stop_update_index)
        self.library_page.btn_index_issues.clicked.connect(self.show_last_index_issue_details)
        self.library_page.btn_fix_missing_vectors.clicked.connect(self.start_fix_missing_vectors)
        self.library_page.btn_cleanup_missing.clicked.connect(self.cleanup_missing_library_vectors)
        self.library_page.btn_vector_details.clicked.connect(self.show_local_vector_details)
        self.library_page.btn_debug_gpu_oom.clicked.connect(self.start_debug_gpu_oom)
        self.library_page.btn_debug_system_oom.clicked.connect(self.start_debug_system_oom)

        self.understanding_page.btn_generate_evidence.clicked.connect(self.start_generate_understanding_evidence)
        self.understanding_page.btn_generate_batch.clicked.connect(self.start_generate_understanding_batch)
        if hasattr(self.understanding_page, "btn_project_tags"):
            self.understanding_page.btn_project_tags.clicked.connect(self.project_understanding_tags_index)
        self.understanding_page.btn_evidence_details.clicked.connect(self.show_local_evidence_details)
        self.understanding_page.btn_export_video_json.clicked.connect(self.export_current_video_understanding_json)
        self.understanding_page.btn_export_recap.clicked.connect(
            lambda *_args: self.export_current_video_recap("plan")
        )
        if hasattr(self.understanding_page, "btn_recap_step_plan"):
            self.understanding_page.btn_recap_step_plan.clicked.connect(
                lambda *_args: self.export_current_video_recap("plan_only")
            )
        if hasattr(self.understanding_page, "btn_recap_step_match"):
            self.understanding_page.btn_recap_step_match.clicked.connect(
                lambda *_args: self.export_current_video_recap("match")
            )
        if hasattr(self.understanding_page, "btn_recap_step_captions"):
            self.understanding_page.btn_recap_step_captions.clicked.connect(
                lambda *_args: self.export_current_video_recap("captions")
            )
        if hasattr(self.understanding_page, "btn_edit_recap_beats"):
            self.understanding_page.btn_edit_recap_beats.clicked.connect(self.edit_current_recap_beats)
        if hasattr(self.understanding_page, "btn_recap_jianying"):
            self.understanding_page.btn_recap_jianying.clicked.connect(self.export_current_recap_jianying)
        if hasattr(self.understanding_page, "btn_recap_fcpxml"):
            self.understanding_page.btn_recap_fcpxml.clicked.connect(self.export_current_recap_fcpxml)
        if hasattr(self.understanding_page, "btn_open_subtitle_library"):
            self.understanding_page.btn_open_subtitle_library.clicked.connect(
                self.open_subtitle_library_for_recap
            )
        if hasattr(self.understanding_page, "btn_extract_asr"):
            self.understanding_page.btn_extract_asr.clicked.connect(self.extract_current_video_asr)
        if hasattr(self.understanding_page, "btn_reload_dialogue_from_library"):
            self.understanding_page.btn_reload_dialogue_from_library.clicked.connect(
                self.reload_understanding_dialogue_from_library
            )
        if hasattr(self.understanding_page, "btn_dialogue_mode_ocr"):
            self.understanding_page.btn_dialogue_mode_ocr.toggled.connect(self._sync_dialogue_extract_label)
        if hasattr(self.understanding_page, "btn_dialogue_mode_asr"):
            self.understanding_page.btn_dialogue_mode_asr.toggled.connect(self._sync_dialogue_extract_label)
        if hasattr(self.understanding_page, "btn_cluster_speakers"):
            self.understanding_page.btn_cluster_speakers.clicked.connect(self.cluster_current_video_speakers)
        if hasattr(self.understanding_page, "btn_rename_speakers"):
            self.understanding_page.btn_rename_speakers.clicked.connect(self.rename_current_video_speakers)
        if hasattr(self.understanding_page, "btn_reset_speakers"):
            self.understanding_page.btn_reset_speakers.clicked.connect(self.reset_current_video_speakers)
        if hasattr(self.understanding_page, "btn_delete_selected_dialogue"):
            self.understanding_page.btn_delete_selected_dialogue.clicked.connect(
                self._delete_selected_understanding_dialogue_cues
            )
        if hasattr(self.understanding_page, "btn_export_dialogue_json"):
            self.understanding_page.btn_export_dialogue_json.clicked.connect(
                self.export_current_video_dialogue_json
            )
        if hasattr(self.understanding_page, "btn_reset_recap_prompt"):
            self.understanding_page.btn_reset_recap_prompt.clicked.connect(self.reset_recap_prompt)
        if hasattr(self.understanding_page, "dialogue_table"):
            self.understanding_page.dialogue_table.cellClicked.connect(
                self._on_understanding_dialogue_cell_clicked
            )
            self.understanding_page.dialogue_table.cellDoubleClicked.connect(
                self._on_understanding_dialogue_cell_double_clicked
            )
            self.understanding_page.dialogue_table.itemChanged.connect(
                self._on_understanding_dialogue_speaker_changed
            )
            selection_model = self.understanding_page.dialogue_table.selectionModel()
            if selection_model is not None:
                selection_model.selectionChanged.connect(
                    self._on_understanding_dialogue_selection_changed
                )
        if hasattr(self.understanding_page, "recap_review_tree"):
            self.understanding_page.recap_review_tree.itemClicked.connect(
                self._on_recap_review_item_clicked
            )
            self.understanding_page.recap_review_tree.itemDoubleClicked.connect(
                self._on_recap_review_item_double_clicked
            )
            self.understanding_page.recap_review_tree.itemSelectionChanged.connect(
                self._sync_recap_review_rewrite_button
            )
        if hasattr(self.understanding_page, "btn_edit_recap_unit_vo"):
            self.understanding_page.btn_edit_recap_unit_vo.clicked.connect(
                self.edit_selected_recap_unit_vo
            )
        if hasattr(self.understanding_page, "btn_recap_shot_up"):
            self.understanding_page.btn_recap_shot_up.clicked.connect(
                lambda: self.move_selected_recap_shot(-1)
            )
        if hasattr(self.understanding_page, "btn_recap_shot_down"):
            self.understanding_page.btn_recap_shot_down.clicked.connect(
                lambda: self.move_selected_recap_shot(1)
            )
        if hasattr(self.understanding_page, "btn_add_recap_shot"):
            self.understanding_page.btn_add_recap_shot.clicked.connect(
                self.add_shot_to_selected_recap_unit
            )
        if hasattr(self.understanding_page, "btn_delete_recap"):
            self.understanding_page.btn_delete_recap.clicked.connect(
                self.delete_selected_recap_review
            )
        self.understanding_page.btn_understanding_setup.clicked.connect(self.open_understanding_settings)
        if hasattr(self.understanding_page, "btn_open_services"):
            self.understanding_page.btn_open_services.clicked.connect(self.open_understanding_settings)
        self.understanding_page.btn_stop.clicked.connect(self.stop_understanding_generation)
        if hasattr(self.understanding_page, "btn_stop_asr"):
            self.understanding_page.btn_stop_asr.clicked.connect(self.stop_understanding_generation)
        self.understanding_services_dialog.btn_save_config.clicked.connect(self.save_understanding_settings)
        self.understanding_services_dialog.btn_test_vlm_connection.clicked.connect(
            self.test_understanding_service_connection
        )
        form = self.understanding_services_dialog.vlm_form
        self.understanding_page.btn_reset_custom_prompts.clicked.connect(self._on_reset_custom_prompts_clicked)
        self.understanding_page.input_caption_language.currentIndexChanged.connect(
            self._on_understanding_caption_language_changed
        )
        if hasattr(self.understanding_page, "input_understanding_mode"):
            self.understanding_page.input_understanding_mode.currentIndexChanged.connect(
                self._on_understanding_mode_changed
            )
        form.input_vlm_provider_mode.currentIndexChanged.connect(self._on_vlm_provider_mode_changed)
        form.input_vlm_provider_preset.currentIndexChanged.connect(self._on_vlm_provider_preset_changed)
        llm_form = self.understanding_services_dialog.llm_form
        llm_form.input_llm_provider_mode.currentIndexChanged.connect(self._on_llm_provider_mode_changed)
        llm_form.input_llm_provider_preset.currentIndexChanged.connect(self._on_llm_provider_preset_changed)
        asr_form = self.understanding_services_dialog.asr_form
        asr_form.input_asr_provider_mode.currentIndexChanged.connect(self._on_asr_provider_mode_changed)
        asr_form.input_asr_provider_preset.currentIndexChanged.connect(self._on_asr_provider_preset_changed)
        self.understanding_page.scope_combo.currentIndexChanged.connect(self._on_understanding_scope_changed)
        self.understanding_page.video_combo.currentIndexChanged.connect(self._on_understanding_video_changed)
        self.understanding_page.chunk_timeline.chunk_clicked.connect(self._on_understanding_chunk_clicked)
        self.understanding_page.chunk_timeline.chunk_double_clicked.connect(self._on_understanding_chunk_double_clicked)
        self.understanding_page.btn_chunk_preview_close.clicked.connect(self._leave_understanding_preview)
        self._understanding_chunk_payloads = {}
        self._understanding_index_chunks = []

        self.settings_page.btn_save.clicked.connect(self.save_settings)
        self.settings_page.btn_reset.clicked.connect(self.reset_settings)
        self.settings_page.btn_open_sampling.clicked.connect(self._open_sampling_rules_dialog)
        self.settings_page.btn_browse_data_root.clicked.connect(self._browse_data_root)
        self.settings_page.btn_browse_ffmpeg_path.clicked.connect(self._browse_ffmpeg_path)
        self.settings_page.btn_browse_model_dir.clicked.connect(self._browse_model_dir)
        self.settings_page.btn_migrate_model_dir.clicked.connect(self._migrate_model_root)
        self.settings_page.btn_migrate_legacy_index.clicked.connect(self._migrate_legacy_index)
        self.settings_page.btn_export_pc_migrate.clicked.connect(self._export_pc_migrate_bundle)
        self.settings_page.btn_import_pc_migrate.clicked.connect(self._import_pc_migrate_bundle)
        self.settings_page.btn_rediscover_models.clicked.connect(self.rediscover_model_profiles)
        self.settings_page.btn_download_runtime_resources.clicked.connect(self.open_runtime_resource_dialog)
        self.settings_page.btn_remove_model_profile.clicked.connect(self.remove_current_model_profile)
        self.settings_page.input_active_model_profile.currentIndexChanged.connect(self._on_active_model_profile_changed)
        self.settings_page.btn_show_runtime_diagnostics.clicked.connect(self.show_runtime_diagnostics)
        self.settings_page.btn_export_logs.clicked.connect(self.export_app_logs)
        self.settings_page.btn_refresh_search_telemetry.clicked.connect(self.refresh_search_telemetry_panel)
        self.settings_page.btn_cleanup_old_data_root.clicked.connect(self.cleanup_old_data_root)
        self.settings_page.btn_cleanup_old_model_dir.clicked.connect(self.cleanup_old_model_dir)
        self.settings_page.btn_copy_agent_api_url.clicked.connect(self.copy_agent_api_url)
        self.settings_page.btn_copy_agent_starter.clicked.connect(self.copy_agent_starter)
        self.settings_page.btn_copy_mcp_config.clicked.connect(self.copy_mcp_config)
        self.settings_page.btn_copy_team_share_url.clicked.connect(self._on_copy_team_share_url)
        self.settings_page.btn_edit_team_client_url.clicked.connect(self._on_edit_team_client_url)
        self.settings_page.input_team_mode.currentIndexChanged.connect(self._on_team_mode_ui_changed)
        # team_server_url is edited via dialog; no inline editingFinished apply.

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

    def _toggle_sidebar(self) -> None:
        self._set_sidebar_hidden(not getattr(self, "_sidebar_hidden", False))

    def _set_sidebar_hidden(self, hidden: bool) -> None:
        """Hide the nav column the way VS Code hides the primary side bar."""
        hidden = bool(hidden)
        self._sidebar_hidden = hidden
        sidebar = getattr(self, "sidebar", None)
        if sidebar is not None:
            sidebar.setVisible(not hidden)
        self._place_sidebar_restore()
        QTimer.singleShot(0, self._give_search_preview_room)

    def _place_sidebar_restore(self) -> None:
        button = getattr(self, "btn_sidebar_restore", None)
        bar = getattr(self, "top_bar", None)
        if button is None or bar is None:
            return
        layout = bar.layout()
        if layout is None:
            return
        hidden = bool(getattr(self, "_sidebar_hidden", False)) and bar.isVisible()
        in_bar = layout.indexOf(button) >= 0
        if hidden:
            if not in_bar:
                layout.insertWidget(0, button, 0, Qt.AlignmentFlag.AlignVCenter)
            button.show()
            return
        if in_bar:
            layout.removeWidget(button)
        button.hide()
        root = getattr(self, "_app_root", None)
        if root is not None and button.parentWidget() is not root:
            button.setParent(root)

    def _give_search_preview_room(self) -> None:
        page = getattr(self, "search_page", None)
        adopt = getattr(page, "adopt_preview_width", None)
        if callable(adopt):
            adopt()

    def _sync_docked_native_surfaces(self) -> None:
        """Hide native preview windows that are not the picture being shown.

        A hidden native host stays on top of the placeholder and keeps the first
        paint of the transport, so startup shows a second control bar in the picture.
        """
        self._park_qt_video_surface()
        host = getattr(self, "preview_video_host", None)
        stack = getattr(self, "preview_surface_stack", None)
        if host is None:
            return
        page = getattr(self, "search_page", None)
        collapsed = bool(getattr(page, "preview_collapsed", False))
        showing = stack is not None and stack.currentWidget() is host and not collapsed
        if showing:
            host.setMinimumSize(0, 0)
            host.setMaximumSize(16777215, 16777215)
            host.show()
            return
        host.hide()
        host.setFixedSize(1, 1)
        try:
            hwnd = int(host.internalWinId() or 0)
        except Exception:
            hwnd = 0
        if not hwnd:
            return
        try:
            import ctypes

            user32 = ctypes.windll.user32
            user32.ShowWindow(hwnd, 0)
            user32.SetWindowPos(hwnd, 0, -32000, -32000, 1, 1, 0x0004 | 0x0010 | 0x0080)
        except Exception:
            return

    def _queue_pinned_page_height(self, height: int) -> None:
        """Apply the search page height once, after a maximize animation settles."""
        self._pending_pinned_height = int(height)
        timer = getattr(self, "_pinned_height_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(40)
            timer.timeout.connect(self._apply_pinned_page_height)
            self._pinned_height_timer = timer
        timer.start()

    def _apply_pinned_page_height(self) -> None:
        page = getattr(self, "_pinned_scroll_page", None)
        height = int(getattr(self, "_pending_pinned_height", 0) or 0)
        if page is None or height <= 80 or page.height() == height:
            return
        page.setFixedHeight(height)

    def _schedule_preview_video_frame(self) -> None:
        """Coalesce layout shifts so the VLC picture follows the preview well."""
        timer = getattr(self, "_preview_frame_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(0)
            timer.timeout.connect(self._sync_preview_video_frame)
            self._preview_frame_timer = timer
        timer.start()

    def _sync_preview_video_frame(self) -> None:
        """Place the native video window on the preview well.

        VLC's child is parented to the top-level window. A layout change that
        only moves the card does not resize that window, so the picture stays
        where it was on screen.
        """
        if getattr(self, "_preview_layout_frozen", False):
            return
        if getattr(self, "_search_preview_embedded", False):
            return
        host = getattr(self, "preview_video_host", None)
        stack = getattr(self, "preview_surface_stack", None)
        page = getattr(self, "search_page", None)
        if host is None or stack is None or stack.currentWidget() is not host:
            return
        if page is not None and getattr(page, "preview_collapsed", False):
            return
        if not host.isVisible() or host.width() < 2 or host.height() < 2:
            return
        if getattr(self, "_preview_frame_syncing", False):
            return
        try:
            hwnd = int(host.internalWinId() or 0)
        except Exception:
            return
        if not hwnd:
            return
        ratio = float(host.devicePixelRatioF() or 1.0)
        origin = host.mapTo(self, QPoint(0, 0))
        x = int(round(origin.x() * ratio))
        y = int(round(origin.y() * ratio))
        width = max(1, int(round(host.width() * ratio)))
        height = max(1, int(round(host.height() * ratio)))
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            rect = wintypes.RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                parent = user32.GetParent(hwnd) or hwnd
                user32.MapWindowPoints(None, parent, ctypes.byref(rect), 2)
                if (
                    rect.left == x
                    and rect.top == y
                    and rect.right - rect.left == width
                    and rect.bottom - rect.top == height
                ):
                    return
            flags = 0x0004 | 0x0010  # SWP_NOZORDER | SWP_NOACTIVATE
            self._preview_frame_syncing = True
            user32.SetWindowPos(hwnd, 0, x, y, width, height, flags)
        except Exception:
            return
        finally:
            self._preview_frame_syncing = False

    def _attach_qt_video_surface(self) -> None:
        """Put the Qt video widget back on the preview stack for the fallback player."""
        video = getattr(self, "video_widget", None)
        stack = getattr(self, "preview_surface_stack", None)
        if video is None or stack is None:
            return
        dont_show = getattr(Qt.WidgetAttribute, "WA_DontShowOnScreen", None)
        if dont_show is not None:
            video.setAttribute(dont_show, False)
        video.setMinimumSize(0, 0)
        video.setMaximumSize(16777215, 16777215)
        if stack.indexOf(video) < 0:
            stack.addWidget(video)

    def _park_qt_video_surface(self) -> None:
        """Keep the unused Qt video window off the picture and the transport.

        Its native window is parented to the top-level window. Left inside the
        preview stack, a hidden surface still paints a faded copy of the controls.
        """
        if getattr(self, "_qt_video_parking_guard", False):
            return
        video = getattr(self, "video_widget", None)
        if video is None:
            return
        stack = getattr(self, "preview_surface_stack", None)
        showing = stack is not None and stack.currentWidget() is video
        if showing:
            self._attach_qt_video_surface()
            return
        self._qt_video_parking_guard = True
        try:
            if stack is not None and stack.indexOf(video) >= 0:
                stack.removeWidget(video)
            parking = getattr(self, "_qt_video_parking", None)
            if parking is not None and video.parentWidget() is not parking:
                video.setParent(parking)
            dont_show = getattr(Qt.WidgetAttribute, "WA_DontShowOnScreen", None)
            if dont_show is not None:
                video.setAttribute(dont_show, True)
            video.hide()
            video.setFixedSize(1, 1)
            try:
                import ctypes

                hwnd = int(video.winId() or 0)
                if hwnd:
                    user32 = ctypes.windll.user32
                    user32.ShowWindow(hwnd, 0)
                    user32.SetWindowPos(hwnd, 0, -32000, -32000, 1, 1, 0x0004 | 0x0010 | 0x0080)
            except Exception:
                pass
        finally:
            self._qt_video_parking_guard = False
        panel = getattr(getattr(self, "search_page", None), "preview_panel", None)
        if panel is not None:
            panel.update()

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

    def _try_paste_clipboard_image(self) -> bool:
        """If the clipboard holds an image (or image file), load it into image/compose search."""
        from src.services.clipboard_image_service import resolve_clipboard_image_path

        clipboard = QApplication.clipboard()
        mime = clipboard.mimeData() if clipboard is not None else None
        # Only steal Ctrl+V when clipboard actually carries image bits or an image file URL.
        # Plain text paste in dialogue/text fields must keep working.
        has_image = bool(mime and mime.hasImage())
        has_image_file = False
        if mime and mime.hasUrls():
            from src.services.clipboard_image_service import is_image_file_path

            for url in mime.urls() or []:
                if is_image_file_path(str(url.toLocalFile() or "")):
                    has_image_file = True
                    break
        if not has_image and not has_image_file:
            return False

        path = resolve_clipboard_image_path(clipboard)
        if not path:
            return False
        self.upload_file_path(path)
        return True

    def _nav_page_index(self, page_name: str) -> int:
        return self._nav_page_order.index(page_name)

    def _init_plugin_features(self) -> None:
        for feature in get_registry().features:
            try:
                feature.on_init(self)
            except Exception:
                raise
        for feature in get_registry().features:
            feature.wire_signals(self)
        self.refresh_plugin_nav_visibility()

    def refresh_plugin_nav_visibility(self) -> None:
        """Show/hide optional plugin nav entries based on ``PageSpec.visible_fn``."""
        sidebar = getattr(self, "sidebar", None)
        if sidebar is None:
            return
        specs = getattr(self, "_plugin_page_specs", None) or {}
        current = ""
        try:
            idx = int(self.pages.currentIndex()) if getattr(self, "pages", None) is not None else -1
            order = list(getattr(self, "_nav_page_order", ()) or ())
            if 0 <= idx < len(order):
                current = order[idx]
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui.py:658")
            current = ""
        for page_id, spec in specs.items():
            button = sidebar.nav_button(page_id)
            if button is None:
                continue
            visible_fn = getattr(spec, "visible_fn", None)
            visible = True
            if callable(visible_fn):
                try:
                    visible = bool(visible_fn())
                except Exception as exc:
                    from src.app.logging_utils import note_swallowed

                    note_swallowed(exc, "ui/windows/gui.py:669")
                    visible = False
            button.setVisible(visible)
            if not visible and current == page_id:
                self.switch_page("search")

    def _alias_dialogue_library_widgets(self) -> None:
        """Indexing still addresses subtitle controls through the video library page."""
        dialogue = self.dialogue_page
        library = self.library_page
        for name in (
            "subtitle_video_tree",
            "dialogue_list",
            "dialogue_table_title",
            "dialogue_table_card",
            "btn_build_dialogue_index",
            "btn_reembed_dialogue",
            "btn_clear_dialogue",
            "btn_import_subtitle_srt",
            "btn_export_dialogue",
            "btn_refresh_dialogue_library",
            "btn_subtitle_sample_advanced",
            "btn_stop_dialogue_index",
            "lbl_subtitle_sample_interval",
            "lbl_subtitle_sample_strategy",
            "lbl_subtitle_ocr_batch",
            "input_subtitle_sample_interval",
            "input_subtitle_sample_strategy",
            "input_subtitle_ocr_batch",
            "subtitle_sample_advanced_row",
        ):
            setattr(library, name, getattr(dialogue, name))

    def _place_library_progress(self, page_name: str) -> None:
        """One progress row follows whichever library page is open."""
        if page_name not in {"library", "dialogue"}:
            return
        row = getattr(self.library_page, "progress_status", None)
        host = self.library_page if page_name == "library" else getattr(self, "dialogue_page", None)
        layout = getattr(host, "progress_host_layout", None) if host is not None else None
        anchor = getattr(host, "progress_host", None) if host is not None else None
        if row is None or layout is None or anchor is None or row.parent() is anchor:
            return
        row.setParent(None)
        layout.addWidget(row)

    def _sync_top_bar(self) -> None:
        bar = getattr(self, "top_bar", None)
        pages = getattr(self, "pages", None)
        if bar is None or pages is None:
            return
        current = pages.currentWidget()
        if isinstance(current, QScrollArea):
            current = current.widget()
        header = getattr(current, "header", None)
        if header is None:
            bar.set_heading("")
            return
        subtitle = ""
        if not header.subtitle.isHidden():
            subtitle = header.subtitle.text()
        badge = ""
        badge_tip = ""
        if not header.badge.isHidden():
            badge = header.badge.text()
            badge_tip = header.badge.toolTip()
        bar.set_heading(header.title.text(), subtitle, badge, badge_tip)

    def switch_page(self, page_name):
        mapping = {name: i for i, name in enumerate(self._nav_page_order)}
        if page_name not in mapping:
            return
        prev_idx = self.pages.currentIndex()
        next_idx = mapping[page_name]
        self.pages.setCurrentIndex(next_idx)
        self.sidebar.set_current_page(page_name)
        search_idx = mapping.get("search")
        understanding_idx = mapping.get("understanding")
        embedded_preview = bool(getattr(self, "_search_preview_embedded", False))
        understanding_preview = bool(getattr(self, "_understanding_preview_embedded", False))
        if search_idx is not None and prev_idx == search_idx and next_idx != search_idx:
            if hasattr(self, "_collapse_preview_maximize"):
                self._collapse_preview_maximize()
            self.preview_controller.stop_preview()
            if hasattr(self, "_reset_preview_chrome"):
                self._reset_preview_chrome()
            if embedded_preview and hasattr(self, "_pause_embedded_preview"):
                self._pause_embedded_preview()
        if (
            understanding_idx is not None
            and prev_idx == understanding_idx
            and next_idx != understanding_idx
            and understanding_preview
            and hasattr(self, "_pause_embedded_preview")
        ):
            self._pause_embedded_preview()
        # A floating preview should not linger on another page. In-page players stay mounted.
        if prev_idx != next_idx and not embedded_preview and not understanding_preview:
            dlg = getattr(self, "_preview_dialog", None)
            if dlg is not None:
                try:
                    dlg.dismiss_for_page_switch()
                except Exception as exc:
                    from src.app.logging_utils import note_swallowed

                    note_swallowed(exc, "ui/windows/gui.py:switch_page")
        if page_name == "search" and embedded_preview and hasattr(self, "_restore_embedded_preview_surface"):
            QTimer.singleShot(0, self._restore_embedded_preview_surface)
        if (
            page_name == "understanding"
            and understanding_preview
            and hasattr(self, "_restore_understanding_preview_surface")
        ):
            QTimer.singleShot(0, self._restore_understanding_preview_surface)
        if page_name == "settings":
            self._refresh_agent_api_status()
            self.refresh_search_telemetry_panel()
        if page_name == "understanding":
            self._settle_understanding_page_layout()
        if page_name in {"library", "dialogue"}:
            self._place_library_progress(page_name)
            if hasattr(self, "_on_library_tab_changed"):
                self._on_library_tab_changed(1 if page_name == "dialogue" else 0)
        if page_name == "gallery":
            controller = getattr(self, "image_gallery_controller", None)
            if controller is not None and not controller.is_busy():
                controller.refresh()
        for feature in get_registry().features:
            feature.on_page_shown(self, page_name)
        self._sync_top_bar()

    def _settle_understanding_page_layout(self) -> None:
        """Switch instantly; defer settings/status/video-list/timeline/dialogue."""
        # Do not touch widgets here — any sync work before the event loop paints
        # makes the sidebar click feel stuck (unlike search/settings/library).
        if getattr(self, "_understanding_page_refresh_pending", False):
            return
        self._understanding_page_refresh_pending = True
        QTimer.singleShot(0, self._deferred_understanding_page_refresh)

    def _update_version_info(self, version_info):
        self.version_info = version_info
        self.apply_texts()
        self._maybe_auto_show_startup_notices()

    def _update_notice_payload(self, notice_payload):
        self.notice_payload = notice_payload

    def _update_about_payload(self, about_payload):
        self.about_payload = about_payload

    def apply_texts(self):
        self.texts = get_texts(self.language)
        t = self.texts
        try:
            config = load_config()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, "ui/windows/gui.py:apply_texts")
            self.show_error_dialog(t["settings_load_failed"], exc)
            return

        self._apply_texts_chrome(t)
        self._apply_texts_search_page(t)
        self._apply_texts_library_page(t)
        self._apply_texts_gallery_page(t)
        self._apply_texts_understanding_page(t)
        self._apply_texts_settings_and_finish(t, config)
        self._sync_top_bar()

    def _finish_startup_sequence(self):
        t0 = time.perf_counter()
        synced_model_dir = sync_model_dir_to_config()
        synced_path = sync_ffmpeg_path_to_config()
        if synced_model_dir:
            self.settings_page.input_model_dir.setText(synced_model_dir)
        if synced_path:
            self.settings_page.input_ffmpeg_path.setText(synced_path)
        self._startup_complete = True
        # CLIP + VLC warmup is deferred until first visual search / library sync.
        # Show UI first; heavy orphan/index cleanup can wait until the event loop is idle.
        t_lib = time.perf_counter()
        self.refresh_library_table()
        _startup_logger.info("refresh_library_table %.2fs", time.perf_counter() - t_lib)
        self.refresh_search_presets_ui()
        self._prompt_resume_partial_indexing()
        self.app_meta_controller.refresh(self.language)
        # Avoid a second blocking remote library dump right after refresh above.
        self._apply_team_mode_settings(refresh_library=False)
        self._apply_agent_api_settings()
        QTimer.singleShot(0, self._bootstrap_understanding_resources)
        QTimer.singleShot(1500, self._idle_maintain_library_metadata)
        QTimer.singleShot(700, self._maybe_auto_show_startup_notices)
        _startup_logger.info("_finish_startup_sequence total %.2fs", time.perf_counter() - t0)

    def _idle_maintain_library_metadata(self) -> None:
        try:
            from src.services.library_service import maintain_library_metadata

            maintain_library_metadata()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui.py:1371")
            pass

    def _bootstrap_understanding_resources(self):
        """Copy built-in understanding profiles/components once after startup (off the page-click path)."""
        try:
            from src.services.understanding_resource_service import (
                ensure_understanding_components_installed,
                ensure_understanding_profiles_installed,
            )

            ensure_understanding_profiles_installed()
            ensure_understanding_components_installed()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui.py:1384")
            pass

    def _on_results_view_mode_clicked(self, button_id: int) -> None:
        mode = "grid" if int(button_id) == 1 else "table"
        self._set_results_view_mode(mode, persist=True, rerender=True)

    def _apply_results_view_mode_from_config(self) -> None:
        from src.app.config import load_config

        mode = str(load_config().get("search_results_view_mode") or "grid").strip().lower()
        self._set_results_view_mode(mode, persist=False, rerender=False)

    def _set_results_view_mode(self, mode: str, *, persist: bool = True, rerender: bool = True) -> None:
        from src.app.config import load_config, save_config
        from ui.widgets.result_view import VIEW_GRID, VIEW_TABLE

        next_mode = VIEW_GRID if str(mode or "").strip().lower() == VIEW_GRID else VIEW_TABLE
        page = self.search_page
        page.result_view.set_view_mode(next_mode, emit=False)
        page.btn_results_view_table.setChecked(next_mode == VIEW_TABLE)
        page.btn_results_view_grid.setChecked(next_mode == VIEW_GRID)
        if persist:
            config = load_config()
            if str(config.get("search_results_view_mode") or "") != next_mode:
                config["search_results_view_mode"] = next_mode
                save_config(config)
        if rerender and getattr(self.search_controller, "_source_hits", None):
            self.search_controller.rebuild_grouped_results(pin_top=False)
        elif rerender and getattr(self.search_controller, "_all_results", None):
            self.search_controller._render_current_page()

    def _save_config_field(self, key: str, value) -> None:
        from src.app.config import load_config, save_config

        config = load_config()
        if config.get(key) == value:
            return
        config[key] = value
        save_config(config)

    def _apply_search_chrome_from_config(self) -> None:
        from src.app.config import load_config

        config = load_config()
        page = self.search_page
        page.set_search_collapsed(bool(config.get("search_query_collapsed")), emit=False)
        page.set_preview_collapsed(bool(config.get("search_preview_collapsed")), emit=False)
        page.set_results_display_scale(
            config.get("search_results_display_scale", 100),
            emit=False,
            snap=True,
        )
        if page.preview_collapsed:
            QTimer.singleShot(0, self._sync_docked_native_surfaces)

    def _on_search_card_collapsed(self, collapsed: bool) -> None:
        self._save_config_field("search_query_collapsed", bool(collapsed))

    def _on_preview_card_collapsed(self, collapsed: bool) -> None:
        self._save_config_field("search_preview_collapsed", bool(collapsed))
        self._sync_docked_native_surfaces()
        if not collapsed:
            self._give_search_preview_room()

    def _on_results_display_scale_settled(self, percent: int) -> None:
        from ui.widgets.result_grid import clamp_result_scale_percent

        percent = clamp_result_scale_percent(percent, snap=True)
        self.search_page.set_results_display_scale(percent, emit=False, snap=True)
        self._save_config_field("search_results_display_scale", percent)
        controller = getattr(self, "search_controller", None)
        ensure = getattr(controller, "_ensure_visible_thumbnails", None)
        if callable(ensure):
            ensure()

    def show_about(self):
        AboutDialog(
            self,
            self.is_dark_mode,
            self.language,
            version_info=self.version_info,
            about=self.about_payload,
        ).exec()

    def show_donate(self):
        DonateDialog(
            self,
            is_dark=self.is_dark_mode,
            language=self.language,
            donate=get_donate_payload(),
        ).exec()

    def open_github(self):
        self._open_social_link("github_url")

    def open_bilibili(self):
        self._open_social_link("bilibili_url")

    def open_qq(self):
        self._open_social_link("qq_url")

    def _open_social_link(self, key: str):
        url = str(get_donate_payload().get(key, "") or "").strip()
        if url:
            open_html_link(url)

    def _refresh_sidebar_icon_buttons(self, texts=None):
        t = texts or self.texts
        social = get_donate_payload()
        icon_size = sidebar_toolbar_icon_size()
        dark = bool(self.is_dark_mode)
        self.sidebar.apply_nav_icons(is_dark=dark)
        bar = getattr(self, "top_bar", None)
        if bar is not None:
            theme_tip = t["theme_switch_to_light"] if dark else t["theme_switch_to_dark"]
            bar.btn_theme.setText("")
            bar.btn_theme.setIcon(theme_toolbar_icon(is_dark=dark))
            bar.btn_theme.setIconSize(icon_size)
            bar.btn_theme.setToolTip(theme_tip)
            bar.btn_github.setIcon(github_toolbar_icon(is_dark=dark))
            bar.btn_github.setIconSize(icon_size)
            bar.btn_github.setToolTip(t["sidebar_github_tooltip"])
            bar.btn_github.setVisible(bool(social.get("github_url")))
            bar.btn_help.setIcon(help_toolbar_icon(is_dark=dark))
            bar.btn_help.setIconSize(icon_size)
            bar.btn_help.setToolTip(t.get("topbar_help_tooltip", "帮助"))
        self.sidebar.btn_donate.setText("")
        self.sidebar.btn_donate.setIcon(donate_toolbar_icon(is_dark=dark))
        self.sidebar.btn_donate.setIconSize(icon_size)
        self.sidebar.btn_donate.setToolTip(t["donate_tooltip"])

        has_bilibili = bool(social.get("bilibili_url"))
        self.sidebar.btn_bilibili.setIcon(bilibili_toolbar_icon(is_dark=dark))
        self.sidebar.btn_bilibili.setIconSize(icon_size)
        self.sidebar.btn_bilibili.setToolTip(t["sidebar_bilibili_tooltip"])
        self.sidebar.btn_bilibili.setVisible(has_bilibili)

        has_qq = bool(social.get("qq_url"))
        self.sidebar.btn_qq.setIcon(qq_toolbar_icon(is_dark=dark))
        self.sidebar.btn_qq.setIconSize(icon_size)
        self.sidebar.btn_qq.setToolTip(t["sidebar_qq_tooltip"])
        self.sidebar.btn_qq.setVisible(has_qq)

    def upload_file(self):
        path, _ = QFileDialog.getOpenFileName(self, self.texts["select_image"], "", self.texts["image_filter"])
        if path:
            self._set_image_query(path, clear_text=True)

    def apply_theme(self):
        self.theme_manager.apply(self.is_dark_mode)
        self.update()
        self._refresh_sidebar_icon_buttons()
        timeline = getattr(getattr(self, "understanding_page", None), "chunk_timeline", None)
        if timeline is not None:
            timeline.update()

    def toggle_theme(self):
        self.is_dark_mode = not self.is_dark_mode
        self.apply_theme()
        config = load_config()
        config["theme"] = "dark" if self.is_dark_mode else "light"
        save_config(config)

    def toggle_language(self):
        self.language = "en" if self.language == "zh" else "zh"
        config = load_config()
        config["language"] = self.language
        save_config(config)
        self.version_info = get_local_version_status(self.language)
        self.notice_payload = get_local_notice_payload(self.language)
        self.about_payload = get_local_about_payload(self.language)
        self.apply_texts()
        self.load_settings_values()
        self.apply_theme()
        self.app_meta_controller.refresh(self.language)

    def show_error_dialog(self, message, exc=None):
        from ui.dialogs.app_message import present_error_dialog

        present_error_dialog(
            self,
            message,
            exc,
            language=self.language,
            is_dark=self.is_dark_mode,
            page=self._current_nav_page_id(),
            title=str(self.texts.get("error_title") or ""),
        )

    def _current_nav_page_id(self) -> str:
        order = list(getattr(self, "_nav_page_order", ()) or ())
        pages = getattr(self, "pages", None)
        if not order or pages is None:
            return ""
        try:
            index = int(pages.currentIndex())
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui.py:current_nav_page")
            return ""
        if 0 <= index < len(order):
            return str(order[index])
        return ""

    def show_info_dialog(self, title, text, kind="info"):
        AppMessageDialog(
            title,
            text,
            kind=kind,
            parent=self,
            is_dark=self.is_dark_mode,
            language=self.language,
        ).exec()

    def show_confirm_dialog(self, title, text, kind="warning", *, confirm_text="", cancel_text=""):
        dialog = AppMessageDialog(
            title,
            text,
            kind=kind,
            parent=self,
            is_dark=self.is_dark_mode,
            language=self.language,
            confirm=True,
            confirm_text=confirm_text,
            cancel_text=cancel_text,
        )
        dialog.exec()
        return dialog.confirmed()

    def _show_startup_migration_notice(self):
        parts = []
        config_notice = pop_migration_notice()
        if config_notice:
            parts.append(
                self.texts["migration_notice_body"].format(
                    config_file=config_notice["config_file"],
                    data_dir=config_notice["data_dir"],
                )
            )

        summary = pop_startup_migration_summary()
        summary_text = self._build_startup_migration_summary_text(summary)
        if summary_text:
            parts.append(summary_text)

        if not parts:
            return

        if config_notice and summary_text:
            title = self.texts["migration_combined_title"]
        elif summary_text:
            title = self.texts["migration_summary_title"]
        else:
            title = self.texts["migration_notice_title"]
        self.show_info_dialog(title, "\n\n".join(parts), kind="info")

    def _build_startup_migration_summary_text(self, summary):
        if not isinstance(summary, dict):
            return ""

        lines = []
        schema_lines = []
        local_files = int(summary.get("migrated_local_asset_files", 0) or 0)
        local_payloads = int(summary.get("migrated_local_payloads", 0) or 0)
        global_payloads = int(summary.get("migrated_global_payloads", 0) or 0)
        remote_payloads = int(summary.get("migrated_remote_payloads", 0) or 0)
        if local_files > 0:
            schema_lines.append(
                self.texts["migration_summary_schema_local_files"].format(count=local_files)
            )
        if local_payloads > 0:
            schema_lines.append(
                self.texts["migration_summary_schema_local_payloads"].format(count=local_payloads)
            )
        if global_payloads > 0:
            schema_lines.append(
                self.texts["migration_summary_schema_global"].format(count=global_payloads)
            )
        if remote_payloads > 0:
            schema_lines.append(
                self.texts["migration_summary_schema_remote"].format(count=remote_payloads)
            )
        if schema_lines:
            lines.append(self.texts["migration_summary_schema_section"])
            lines.extend(schema_lines)

        video_lines = []
        migrated_video_ids = int(summary.get("migrated_video_ids", 0) or 0)
        failed_video_ids = int(summary.get("failed_video_ids", 0) or 0)
        if migrated_video_ids > 0:
            video_lines.append(
                self.texts["migration_summary_video_id_migrated"].format(count=migrated_video_ids)
            )
        if failed_video_ids > 0:
            video_lines.append(
                self.texts["migration_summary_video_id_failed"].format(count=failed_video_ids)
            )
        if summary.get("pending_legacy"):
            video_lines.append(self.texts["migration_summary_video_id_pending"])
        if video_lines:
            lines.append(self.texts["migration_summary_video_id_section"])
            lines.extend(video_lines)

        if summary.get("search_index_upgraded"):
            if int(summary.get("lance_videos_imported", 0) or 0) > 0 or int(
                summary.get("lance_legacy_removed", 0) or 0
            ) > 0:
                lines.append(self.texts["migration_summary_lance_section"])
                imported = int(summary.get("lance_videos_imported", 0) or 0)
                if imported > 0:
                    lines.append(
                        self.texts["migration_summary_lance_imported"].format(count=imported)
                    )
                removed = int(summary.get("lance_legacy_removed", 0) or 0)
                if removed > 0:
                    lines.append(
                        self.texts["migration_summary_lance_legacy_removed"].format(count=removed)
                    )
                failed = int(summary.get("lance_videos_failed", 0) or 0)
                if failed > 0:
                    lines.append(
                        self.texts["migration_summary_lance_import_failed"].format(count=failed)
                    )
            else:
                lines.append(self.texts["migration_summary_search_index_section"])
                lines.append(
                    self.texts["migration_summary_search_index_built"].format(
                        count=int(summary.get("search_index_libraries_built", 0) or 0),
                    )
                )
                if summary.get("search_index_global_built"):
                    lines.append(self.texts["migration_summary_search_index_global"])

        backup_dir = str(summary.get("backup_dir", "") or "").strip()
        if backup_dir:
            lines.append(self.texts["migration_summary_backup"].format(path=backup_dir))

        if not lines:
            return ""
        return self.texts["migration_summary_intro"] + "\n\n" + "\n".join(lines)

    def _prompt_resume_partial_indexing(self):
        partial_libraries = list_partial_libraries(include_offline=False)
        if not partial_libraries or self.indexing_controller.is_running():
            return

        if len(partial_libraries) == 1:
            message = self.texts["partial_resume_body_single"].format(library=partial_libraries[0])
        else:
            message = self.texts["partial_resume_body_multi"].format(count=len(partial_libraries))

        if not self.show_confirm_dialog(
            self.texts["partial_resume_title"],
            message,
            kind="warning",
        ):
            return

        self.switch_page("library")
        self.library_page.lbl_status.setText(self.texts["partial_resume_status"])
        self.start_update_index()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            dropped_path = urls[0].toLocalFile()
            self.upload_file_path(dropped_path)

    def upload_file_path(self, path):
        if self._search_active_tab() == self.SEARCH_TAB_COMPOSE:
            self.search_page.search_panel.compose_form.add_image(path)
            self.switch_page("search")
            self._set_search_query_tab(self.SEARCH_TAB_COMPOSE)
            self._refresh_search_panel_state()
            return
        if self._search_active_tab() == self.SEARCH_TAB_GALLERY:
            self.search_page.search_panel.gallery_form.add_image(path)
            self.switch_page("search")
            self._set_search_query_tab(self.SEARCH_TAB_GALLERY)
            self._refresh_search_panel_state()
            return
        self._set_image_query(path, clear_text=False)
        self.switch_page("search")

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

    def _set_image_query(self, path, clear_text):
        from src.core.image_io import pixmap_from_image_path

        self._set_search_query_tab(self.SEARCH_TAB_IMAGE)
        self.current_img_path = path
        pixmap = pixmap_from_image_path(path, 420, 280)
        if pixmap.isNull():
            self.search_page.lbl_status.setText(self.texts["image_load_failed"])
            return
        self.search_page.img_label.setPixmap(pixmap)
        self.search_page.img_label.set_path(path)
        if clear_text:
            self.search_page.search_panel.clear_text_query()
        self.search_page.lbl_status.setText(self.texts["image_loaded"])
        self._refresh_search_panel_state()
