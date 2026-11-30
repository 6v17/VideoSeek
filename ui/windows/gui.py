from PySide6.QtCore import QEvent
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QVBoxLayout,
    QWidget,
)

from src.app.config import get_app_version
from ui.widgets.layout import WINDOW_SIZES, apply_window_size
from ui.widgets.preview_panel import scroll_ancestor_vertically as _scroll_ancestor_vertically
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
        self._init_window_fields()
        self.init_ui()
        self._init_plugin_features()
        self._bind_theme_and_meta()
        self._bind_indexing_controller()
        self._bind_understanding_controller()
        self._bind_preview_controller()
        self._bind_search_session()
        self._bind_mobile_bridge()
        self._bind_share_controllers()
        self._bind_runtime_resources()
        self._init_ui_state()
        self._bind_preview_player()
        self._update_preview_action_button_styles()
        self._init_system_tray()
        self._present_main_window()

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

        content_column = self._build_window_chrome(main_layout, central)
        column_layout = content_column.layout()

        self._build_content_pages(main_layout, column_layout, content_column)
        self._install_docked_preview_surface()

        self._wire_result_table_preview()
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
        self._accept_search_file_drag(event)

    def dropEvent(self, event):
        self._drop_search_file(event)

    def closeEvent(self, event):
        self._close_main_window(event)
