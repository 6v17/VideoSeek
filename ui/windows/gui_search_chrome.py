"""Search results view mode and the collapsible search chrome."""

from PySide6.QtCore import QTimer


class SearchChromeGuiMixin:
    """Persists how the search page shows results, query, and preview."""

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
            from ui.windows.gui_sidebar import adopt_search_preview_width

            adopt_search_preview_width(self)

    def _on_results_display_scale_settled(self, percent: int) -> None:
        from ui.widgets.result_grid import clamp_result_scale_percent

        percent = clamp_result_scale_percent(percent, snap=True)
        self.search_page.set_results_display_scale(percent, emit=False, snap=True)
        self._save_config_field("search_results_display_scale", percent)
        controller = getattr(self, "search_controller", None)
        ensure = getattr(controller, "_ensure_visible_thumbnails", None)
        if callable(ensure):
            ensure()
