"""Page stack, plugin nav, and the top-bar heading."""

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QScrollArea

from src.app.plugins import get_registry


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
