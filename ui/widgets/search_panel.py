"""Local search panel with image/text query tabs and shared scope + mobile upload."""


from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QLabel,
    QSizePolicy,
    QTextEdit,
    QWidget,
)

from ui.widgets.layout import (
    COMPONENT_SIZES,
)
from ui.widgets.scaffold import VSCard
from ui.widgets.styles import repolish_widget

from ui.widgets.search_panel_build import SearchPanelBuildMixin
from ui.widgets.search_query_widgets import SearchScopeSelect as SearchScopeSelect


class SearchPanel(VSCard, SearchPanelBuildMixin):
    TAB_IMAGE = 0
    TAB_TEXT = 1
    TAB_COMPOSE = 2
    TAB_DIALOGUE = 3

    def __init__(self, parent=None):
        card_margin = int(COMPONENT_SIZES.get("search_panel_card_margin", 8))
        card_margin_v = int(COMPONENT_SIZES.get("search_panel_card_margin_v", 4))
        row_spacing = int(COMPONENT_SIZES.get("search_panel_block_gap", 4))
        super().__init__(
            parent,
            margins=(card_margin, card_margin_v, card_margin, card_margin_v),
            spacing=row_spacing,
        )
        layout = self.content_layout
        layout.setSpacing(row_spacing)

        self._sp_combo_width = int(COMPONENT_SIZES.get("search_option_combo_width", 96))
        self._sp_scope_select_width = int(COMPONENT_SIZES.get("search_scope_select_width", 120))
        self._sp_field_label_width = int(COMPONENT_SIZES.get("search_field_label_width", 96))
        self._sp_field_gap = int(COMPONENT_SIZES.get("search_field_gap", 4))
        self._sp_group_gap = int(COMPONENT_SIZES.get("search_controls_group_gap", 12))
        self._sp_group1_width = self._sp_field_label_width + self._sp_field_gap + self._sp_scope_select_width
        self._sp_combo_policy = QSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        self._init_search_query_inputs()
        self._init_search_mode_controls()
        self._assemble_search_filters_and_layout(layout)

    @staticmethod
    def _configure_field_label(label: QLabel) -> None:
        # Size to text; do not lock a fixed px width (EN "Search scope" needs ~90px).
        label.setMinimumWidth(0)
        label.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    @staticmethod
    def _configure_field_group(container: QWidget, *, width: int) -> None:
        container.setMinimumWidth(width)
        container.setSizePolicy(
            QSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        )

    def apply_viewport_budget(self, viewport_height: int | None) -> None:
        """Keep the query bar at one fixed strip. Results own the leftover height."""
        del viewport_height
        self._sync_card_height()

    def _on_filters_toggled(self, opened: bool) -> None:
        self.filters_panel.setVisible(bool(opened))
        self._sync_card_height()
        self._apply_filter_summary_visibility()

    def apply_query_action_icons(self, is_dark: bool) -> None:
        from ui.widgets.search_action_icons import bookmark_icon, search_icon, sliders_icon, trash_icon
        from ui.widgets.styles import theme_color_map

        colors = theme_color_map(bool(is_dark))
        self._query_icon_colors = colors
        size = QSize(16, 16)
        self.btn_search.setIcon(search_icon(color=colors["INVERSE_TEXT"], disabled=colors["MUTED"]))
        self.btn_search.setIconSize(size)
        self.btn_clear.setIcon(trash_icon(color=colors["HEADLINE"], disabled=colors["MUTED"]))
        self.btn_clear.setIconSize(size)
        save_preset = getattr(self, "btn_save_preset", None)
        manage = getattr(self, "btn_manage_presets", None)
        if save_preset is not None:
            save_preset.setIcon(bookmark_icon(color=colors["HEADLINE"], disabled=colors["MUTED"]))
            save_preset.setIconSize(size)
        if manage is not None:
            manage.setIcon(sliders_icon(color=colors["HEADLINE"], disabled=colors["MUTED"]))
            manage.setIconSize(size)
        self._sync_filter_icon()

    def _sync_filter_icon(self, *_args) -> None:
        colors = getattr(self, "_query_icon_colors", None)
        if not colors:
            return
        from ui.widgets.search_action_icons import chevron_icon

        opened = bool(self.btn_filters.isChecked())
        color = colors["ACCENT"] if opened else colors["HEADLINE"]
        self.btn_filters.setIcon(
            chevron_icon(up=opened, color=color, disabled=colors["MUTED"])
        )
        self.btn_filters.setIconSize(QSize(16, 16))

    def set_score_thresholds(self, **scores: float) -> None:
        for kind, score in scores.items():
            if kind not in self._score_values:
                continue
            self._score_values[kind] = max(0, min(100, int(round(float(score) * 100))))
        self.show_score_kind(self._score_kind)

    def show_score_kind(self, kind: str | None) -> None:
        """Show the floor for the active mode. Tag search has no similarity percent."""
        normalized = str(kind or "").strip().lower()
        if normalized not in self._score_values:
            normalized = ""
        self._score_kind = normalized or None
        self.score_cluster.setVisible(self._score_kind is not None)
        if self._score_kind is None:
            return
        percent = int(self._score_values[self._score_kind])
        self._set_score_readout(percent)
        if self.score_input.value() == percent:
            return
        self.score_input.blockSignals(True)
        self.score_input.setValue(percent)
        self.score_input.blockSignals(False)

    def _set_score_readout(self, value: int) -> None:
        self.score_value.setText(f"{int(value)}%")

    def _remember_score(self, value: int) -> None:
        self._set_score_readout(value)
        if self._score_kind:
            self._score_values[self._score_kind] = int(value)

    def score_threshold(self, kind: str) -> float:
        normalized = str(kind or "").strip().lower()
        if normalized == self._score_kind:
            percent = int(self.score_input.value())
        else:
            percent = int(self._score_values.get(normalized, self._score_defaults.get(normalized, 0)))
        return max(0.0, min(1.0, percent / 100.0))

    def _compose_tab_active(self) -> bool:
        stack = getattr(self, "query_stack", None)
        form = getattr(self, "compose_form", None)
        return stack is not None and form is not None and stack.currentWidget() is form

    def _sync_compose_preset_row(self, *_args) -> None:
        row = getattr(self, "compose_presets_row", None)
        if row is None:
            return
        visible = self._compose_tab_active()
        self._compose_presets_open = visible
        row.setVisible(visible)
        save = getattr(self, "btn_save_preset", None)
        if save is not None:
            save.setVisible(visible)
        self._sync_card_height()

    def set_query_collapsed(self, collapsed: bool) -> None:
        """Keep the same收起 button on the left. Only the query body folds away."""
        collapsed = bool(collapsed)
        self._query_collapsed = collapsed
        body = getattr(self, "search_body", None)
        if body is not None:
            body.setVisible(not collapsed)
        tabs = getattr(self, "search_query_tabs", None)
        if tabs is not None:
            tabs.setVisible(not collapsed)
        hint = getattr(self, "lbl_active_model", None)
        if hint is not None:
            hint.setVisible(not collapsed)
        self._sync_card_height()

    def _sync_card_height(self) -> None:
        """Open bar stays at the compact strip height. A folded card is only the header button."""
        if getattr(self, "_query_collapsed", False):
            margins = self.content_layout.contentsMargins()
            self.setFixedHeight(margins.top() + margins.bottom() + 28)
            return
        extra = 0
        spacing = int(self.content_layout.spacing())
        if getattr(self, "_compose_presets_open", False):
            row = getattr(self, "compose_presets_row", None)
            row_h = 32 if row is None else int(row.height() or row.sizeHint().height() or 32)
            extra += row_h + spacing
        if self.btn_filters.isChecked():
            extra += int(self._filter_row_height) + spacing
        self.setFixedHeight(int(self._default_height or 116) + extra)

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().resizeEvent(event)
        self._sync_query_anchor()

    def _query_field_width(self) -> int:
        """Every query field takes about 55% of the bar so the actions sit against it."""
        margins = self.content_layout.contentsMargins()
        inner = max(0, self.width() - margins.left() - margins.right())
        if inner < 160:
            inner = 160
        target = int(inner * 0.55)
        floor = 160
        ceiling = max(floor, inner - 240)
        return max(floor, min(target, ceiling))

    def _sync_query_anchor(self) -> None:
        """Keep every query field the same width, with spare space after the buttons."""
        lay = getattr(self, "_query_row", None)
        if lay is None:
            return
        stack_index = lay.indexOf(self.query_stack)
        tail = lay.count() - 1
        if stack_index < 0 or tail <= stack_index:
            return
        preferred = self._query_field_width()
        reserved = lay.spacing() * max(0, lay.count() - 1)
        for index in range(lay.count()):
            item = lay.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is None or widget is self.query_stack or not widget.isVisible():
                continue
            reserved += max(widget.sizeHint().width(), widget.minimumSizeHint().width())
        margins = self.content_layout.contentsMargins()
        inner = max(0, self.width() - margins.left() - margins.right())
        room = max(120, inner - reserved) if inner else preferred
        width = min(preferred, room)
        self.query_stack.setMinimumWidth(0)
        self.query_stack.setMaximumWidth(max(120, width))
        lay.setStretch(stack_index, 10)
        lay.setStretch(tail, 1)

    def set_filter_summary(self, text: str) -> None:
        """Quiet reminder of filters that are not at their default."""
        full = " ".join(str(text or "").split())
        self._filter_summary = full
        self.lbl_filter_summary.setToolTip(full)
        if full:
            shown = self.lbl_filter_summary.fontMetrics().elidedText(
                full,
                Qt.TextElideMode.ElideRight,
                260,
            )
            self.lbl_filter_summary.setText(shown)
        else:
            self.lbl_filter_summary.clear()
        self.btn_filters.setProperty("active", bool(full))
        repolish_widget(self.btn_filters)
        self._apply_filter_summary_visibility()

    def _apply_filter_summary_visibility(self) -> None:
        self.lbl_filter_summary.setVisible(bool(self._filter_summary) and not self.btn_filters.isChecked())

    def _apply_query_box_height(self) -> None:
        """Give the query field two text lines without growing the card."""
        card = int(self._default_height or COMPONENT_SIZES.get("search_panel_open_height", 100))
        margins = self.content_layout.contentsMargins()
        margin_v = int(margins.top() + margins.bottom())
        spacing = int(self.content_layout.spacing())
        tabs = self.search_query_tabs.height() or 32
        # Panel border sits outside the layout.
        available = card - margin_v - spacing - int(tabs) - 2
        line = max(16, self.fontMetrics().lineSpacing())
        two_lines = line * 2 + 14
        # Use the card's leftover height so the field is at least two lines tall.
        height = available if available >= two_lines else max(36, available)
        self.query_stack.setFixedHeight(height)
        field = getattr(self, "text_query_field", None)
        if field is not None:
            field.setFixedHeight(height)
            self.text_search.setFixedHeight(max(24, height - 4))
        else:
            self.text_search.setFixedHeight(height)
        self.dialogue_search.setFixedHeight(height)
        for editor in (self.text_search, self.dialogue_search):
            editor.document().setDocumentMargin(2)
            editor.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
            editor.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            editor.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tags_form.apply_bar_height(height)
        self.compose_form.apply_inline_height(height)
        self.gallery_form.apply_inline_height(height)
        self.img_label.apply_bar_height(height)
        self.lbl_image_path.setFixedHeight(min(32, height))

    def relayout_inline_fields(self) -> None:
        """Hug each label to its text and size dropdowns to their copy."""
        labels = [
            getattr(self, name, None)
            for name in (
                "search_scope_label",
                "skip_edges_label",
                "search_mode_label",
                "text_search_enhance_label",
                "image_search_mode_label",
                "dialogue_search_mode_label",
                "score_label",
                "result_grouping_label",
            )
        ]
        labeled = [label for label in labels if isinstance(label, QLabel)]
        if not labeled:
            return
        pad = int(getattr(self, "_field_label_pad", 4))
        label_widths = {}
        for label in labeled:
            text = str(label.text() or "").strip()
            if not text:
                label.setMinimumWidth(0)
                label.setMaximumWidth(16777215)
                label_widths[label] = 0
                continue
            width = int(label.fontMetrics().horizontalAdvance(text)) + pad + 6
            label.setMinimumWidth(width)
            label.setMaximumWidth(width)
            label_widths[label] = width

        field_gap = int(getattr(self, "_field_gap", 4))
        group_gap = int(getattr(self, "_group_gap", 8))
        scope_w = self._fit_combo_width(self.search_scope_select, floor=72, cap=180)
        skip_w = self._fit_combo_width(getattr(self, "btn_skip_edges", None), floor=72, cap=160)
        mode_w = self._fit_combo_width(self.search_mode, floor=72, cap=180)
        image_mode_w = self._fit_combo_width(self.image_search_mode, floor=72, cap=180)
        dialogue_mode_w = self._fit_combo_width(self.dialogue_search_mode, floor=72, cap=180)
        enhance_w = self._fit_combo_width(self.text_search_enhance, floor=64, cap=120)

        def _cluster_width(label, control_width) -> int:
            return int(label_widths.get(label, 0)) + field_gap + int(control_width)

        if hasattr(self, "search_scope_cluster"):
            self.search_scope_cluster.setMinimumWidth(
                _cluster_width(self.search_scope_label, scope_w)
            )
        if hasattr(self, "skip_edges_cluster"):
            self.skip_edges_cluster.setMinimumWidth(
                _cluster_width(self.skip_edges_label, skip_w)
            )
        if hasattr(self, "image_search_mode_cluster"):
            self.image_search_mode_cluster.setMinimumWidth(
                _cluster_width(self.image_search_mode_label, image_mode_w)
            )
        if hasattr(self, "dialogue_search_mode_cluster"):
            self.dialogue_search_mode_cluster.setMinimumWidth(
                _cluster_width(self.dialogue_search_mode_label, dialogue_mode_w)
            )
        if hasattr(self, "score_cluster"):
            readout = int(self.score_value.width() or 40)
            slider_w = int(self.score_input.width() or 148)
            self.score_cluster.setMinimumWidth(
                _cluster_width(self.score_label, slider_w + field_gap + readout)
            )
        if hasattr(self, "text_granularity_cluster"):
            mode_only = _cluster_width(self.search_mode_label, mode_w)
            enhance = getattr(self, "text_search_enhance", None)
            enhance_label = getattr(self, "text_search_enhance_label", None)
            show_enhance = (
                enhance is not None
                and enhance.isVisible()
                and enhance_label is not None
                and enhance_label.isVisible()
            )
            with_enhance = mode_only + group_gap + _cluster_width(enhance_label, enhance_w)
            self._text_options_width_with_enhance = with_enhance
            self._text_options_width_mode_only = mode_only
            self.text_granularity_cluster.setMinimumWidth(with_enhance if show_enhance else mode_only)

        row1 = _cluster_width(self.search_scope_label, scope_w)
        skip_label = getattr(self, "skip_edges_label", None)
        row2 = _cluster_width(skip_label, skip_w) + group_gap + int(
            getattr(self, "_text_options_width_with_enhance", 0) or 0
        )
        card_margin = int(COMPONENT_SIZES.get("search_panel_card_margin", 8)) * 2
        fitted = max(row1, row2) + card_margin
        ceiling = int(getattr(self, "_width_ceiling", fitted) or fitted)
        # A little wider than the tight fit, and never narrower than the original panel.
        self._default_width = max(fitted + 36, ceiling)
        # Preferred width only. A hard minimum pushes the card past the window edge.
        self.setMinimumWidth(0)

    def _fit_combo_width(self, combo, *, floor: int, cap: int) -> int:
        if combo is None:
            return int(floor)
        longest = 0
        fm = combo.fontMetrics()
        for index in range(combo.count()):
            longest = max(longest, int(fm.horizontalAdvance(combo.itemText(index))))
        if longest <= 0:
            longest = int(fm.horizontalAdvance(combo.currentText() or ""))
        # Left pad, the chevron, and the gap Qt keeps beside the arrow.
        width = max(int(floor), min(int(cap), longest + 56))
        combo.setFixedWidth(width)
        return width

    def sizeHint(self):

        height = int(self.minimumHeight() or self._default_height)
        return QSize(max(int(self._default_width), 1), height)

    def text_query(self) -> str:
        return self.text_search.toPlainText().strip()

    def set_text_query(self, text: str) -> None:
        self.text_search.setPlainText(str(text or ""))

    def clear_text_query(self) -> None:
        self.text_search.clear()

    def dialogue_query(self) -> str:
        return self.dialogue_search.toPlainText().strip()

    def set_dialogue_query(self, text: str) -> None:
        self.dialogue_search.setPlainText(str(text or ""))

    def clear_dialogue_query(self) -> None:
        self.dialogue_search.clear()

    def tags_query(self) -> str:
        form = getattr(self, "tags_form", None)
        if form is not None:
            terms = form.search_terms()
            if terms:
                return " · ".join(terms)
            return form.filter_text()
        return self.tags_search.text().strip() if hasattr(self.tags_search, "text") else ""

    def tag_search_terms(self) -> list[str]:
        form = getattr(self, "tags_form", None)
        if form is not None:
            return form.search_terms()
        query = self.tags_query()
        return [query] if query else []

    def set_tags_query(self, text: str) -> None:
        form = getattr(self, "tags_form", None)
        value = str(text or "").strip()
        if form is None:
            if hasattr(self.tags_search, "setText"):
                self.tags_search.blockSignals(True)
                self.tags_search.setText(value)
                self.tags_search.blockSignals(False)
            return
        form._suppress_selection_signal = True
        try:
            form.clear(emit=False)
            if not value:
                return
            if " · " in value:
                for part in value.split(" · "):
                    form.add_tag(part.strip(), clear_filter=False, emit=False)
                form.set_filter_text("")
            else:
                form.add_tag(value, clear_filter=True, emit=False)
        finally:
            form._suppress_selection_signal = False

    def clear_tags_query(self) -> None:
        form = getattr(self, "tags_form", None)
        if form is not None:
            form.clear()
            return
        if hasattr(self.tags_search, "clear"):
            self.tags_search.blockSignals(True)
            self.tags_search.clear()
            self.tags_search.blockSignals(False)

    def show_tag_suggestions(self, tags: list[str]) -> None:
        form = getattr(self, "tags_form", None)
        if form is not None:
            form.set_suggestions(list(tags or []))

    def hide_tag_suggestions(self) -> None:
        # Inline list stays visible; clear only when idle with no chips/filter.
        form = getattr(self, "tags_form", None)
        if form is not None and not form.filter_text() and not form.selected_tags():
            form.set_suggestions([])
