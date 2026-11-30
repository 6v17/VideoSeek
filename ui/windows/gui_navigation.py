"""Page stack, plugin nav, and the top-bar heading."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.app.config import get_app_version
from src.app.plugins import get_registry, resolve_nav_page_order
from ui.controllers.image_gallery_controller import ImageGalleryController
from ui.widgets.components import LibraryPage, SearchPage
from ui.widgets.dialogue_library_page import DialogueLibraryPage
from ui.widgets.image_gallery_page import ImageGalleryPage
from ui.widgets.settings import SettingsPage
from ui.widgets.understanding_page import UnderstandingEvidencePage
from ui.widgets.layout import WINDOW_SIZES, apply_window_size


class NavigationGuiMixin:
    """Switches stacked pages and keeps the top bar in step."""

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

            note_swallowed(exc, "ui/windows/gui_navigation.py:plugin_nav")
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

                    note_swallowed(exc, "ui/windows/gui_navigation.py:plugin_visible")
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

                    note_swallowed(exc, "ui/windows/gui_navigation.py:switch_page")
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

    def _build_content_pages(self, main_layout, column_layout, content_column):
        """Stack the builtin pages and any plugin pages."""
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

    def _wire_shell_commands(self):
        """Connect sidebar pages, the top bar, and the gallery controller."""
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

    def _assemble_main_window(self):
        """Build the root column, pages, and the docked preview surface."""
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
        prime = getattr(self.search_page, "_prime_docked_preview", None)
        if callable(prime):
            prime()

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
