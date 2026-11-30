from PySide6.QtWidgets import QMainWindow

from ui.windows.gui_settings import SettingsGuiMixin
from ui.windows.gui_settings_storage import SettingsStorageMixin
from ui.windows.gui_settings_team import SettingsTeamMixin
from ui.windows.gui_settings_sampling import SettingsSamplingMixin
from ui.windows.gui_settings_agent import SettingsAgentMixin
from ui.windows.gui_preview import PreviewGuiMixin
from ui.windows.gui_preview_strip import PreviewStripMixin
from ui.windows.gui_preview_export import PreviewExportMixin
from ui.windows.gui_preview_surface import PreviewSurfaceGuiMixin
from ui.windows.gui_sidebar import SidebarGuiMixin
from ui.windows.gui_startup_finish import StartupFinishGuiMixin
from ui.windows.gui_library import LibraryGuiMixin
from ui.windows.gui_library_indexing import LibraryIndexingGuiMixin
from ui.windows.gui_library_index_issues import LibraryIndexIssuesMixin
from ui.windows.gui_understanding_settings import UnderstandingSettingsMixin
from ui.windows.gui_understanding_timeline import UnderstandingTimelineMixin
from ui.windows.gui_understanding import UnderstandingGuiMixin
from ui.windows.gui_understanding_dialogue import UnderstandingDialogueMixin
from ui.windows.gui_understanding_asr import UnderstandingAsrGuiMixin
from ui.windows.gui_understanding_llm import UnderstandingLlmGuiMixin
from ui.windows.gui_runtime import RuntimeGuiMixin
from ui.windows.gui_model_packages import ModelPackagesGuiMixin
from ui.windows.gui_ui_state import AppUiStateMixin
from ui.windows.gui_tray import TrayGuiMixin
from ui.windows.gui_startup_migration import StartupMigrationGuiMixin
from ui.windows.gui_startup_notices import StartupNoticesGuiMixin
from ui.windows.gui_search_scope import SearchScopeGuiMixin
from ui.windows.gui_search_panel_state import SearchPanelStateMixin
from ui.windows.gui_search_actions import SearchActionsGuiMixin
from ui.windows.gui_shell_links import ShellLinksGuiMixin
from ui.windows.gui_navigation import NavigationGuiMixin
from ui.windows.gui_theme_language import ThemeLanguageGuiMixin
from ui.windows.gui_messages import MessageDialogsGuiMixin
from ui.windows.gui_shot_list import ShotListGuiMixin
from ui.windows.gui_apply_texts import ApplyTextsGuiMixin
from ui.windows.gui_apply_page_texts import ApplyPageTextsMixin
from ui.windows.gui_apply_shell_texts import ApplyShellTextsMixin


class MainWindow(
    QMainWindow,
    StartupMigrationGuiMixin,
    StartupNoticesGuiMixin,
    TrayGuiMixin,
    ApplyTextsGuiMixin,
    ApplyPageTextsMixin,
    ApplyShellTextsMixin,
    SettingsGuiMixin,
    SettingsStorageMixin,
    SettingsTeamMixin,
    SettingsSamplingMixin,
    SettingsAgentMixin,
    PreviewGuiMixin,
    PreviewStripMixin,
    PreviewExportMixin,
    PreviewSurfaceGuiMixin,
    SidebarGuiMixin,
    StartupFinishGuiMixin,
    LibraryGuiMixin,
    LibraryIndexingGuiMixin,
    LibraryIndexIssuesMixin,
    UnderstandingSettingsMixin,
    UnderstandingTimelineMixin,
    UnderstandingGuiMixin,
    UnderstandingDialogueMixin,
    UnderstandingLlmGuiMixin,
    UnderstandingAsrGuiMixin,
    RuntimeGuiMixin,
    AppUiStateMixin,
    ModelPackagesGuiMixin,
    SearchScopeGuiMixin,
    SearchPanelStateMixin,
    SearchActionsGuiMixin,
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
        self._assemble_main_window()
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

    def eventFilter(self, watched, event):  # noqa: N802
        self._on_shell_resize(watched, event)
        self._on_preview_surface_event(watched, event)
        if self._consume_pasted_image(event):
            return True
        scrolled = self._scroll_native_preview(watched, event)
        if scrolled is not None:
            return scrolled
        return super().eventFilter(watched, event)

    def dragEnterEvent(self, event):
        self._accept_search_file_drag(event)

    def dropEvent(self, event):
        self._drop_search_file(event)

    def closeEvent(self, event):
        self._close_main_window(event)
