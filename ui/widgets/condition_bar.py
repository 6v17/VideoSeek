"""Condition chips live inside the text query field. Hidden until a search has conditions."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from ui.controllers.condition_layers import TAU_DEFAULT, TAU_STRICT, TAU_WIDE
from ui.widgets.button_roles import set_button_role
from ui.widgets.styles import repolish_widget

_TIERS = (TAU_WIDE, TAU_DEFAULT, TAU_STRICT)
_BAR_HEIGHT = 32


class ConditionChip(QFrame):
    remove_requested = Signal(int)
    override_requested = Signal(int, str)

    def __init__(self, index: int, text: str, *, override: str, mark: str, texts: dict, anchor: bool = False, parent=None):
        super().__init__(parent)
        self._index = int(index)
        self._texts = dict(texts or {})
        self._override = str(override or "")
        self._anchor = bool(anchor)
        self.setObjectName("ConditionChip")
        self.setProperty("anchor", "true" if self._anchor else "false")
        self.setProperty("override", "true" if self._override else "false")
        self.setFixedHeight(26)
        self._press_timer = QTimer(self)
        if not self._anchor:
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.customContextMenuRequested.connect(self._open_menu_at)
        self._press_timer.setSingleShot(True)
        self._press_timer.timeout.connect(self._open_menu_here)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 4, 0)
        layout.setSpacing(4)

        label = QLabel(self._elide(text))
        label.setObjectName("ConditionChipLabel")
        label.setToolTip(text)
        label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(label, 0, Qt.AlignmentFlag.AlignVCenter)
        if mark:
            badge = QLabel(mark)
            badge.setObjectName("ConditionChipMark")
            badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)

        close = QPushButton("×")
        set_button_role(close, "GhostButton", chrome="conditionClose")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setFixedSize(16, 16)
        tip_key = "condition_clear_search_tip" if self._anchor else "condition_remove_tip"
        close.setToolTip(str(self._texts.get(tip_key) or ""))
        close.clicked.connect(lambda: self.remove_requested.emit(self._index))
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignVCenter)
        repolish_widget(self)

    def _elide(self, text: str) -> str:
        raw = str(text or "").strip()
        width = self.fontMetrics().horizontalAdvance(raw)
        if width <= 140:
            return raw
        return self.fontMetrics().elidedText(raw, Qt.TextElideMode.ElideRight, 140)

    def mousePressEvent(self, event):  # noqa: N802
        if self._anchor:
            super().mousePressEvent(event)
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._open_menu_here()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_timer.start(450)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802
        self._press_timer.stop()
        super().mouseReleaseEvent(event)

    def _open_menu_at(self, pos) -> None:
        self._open_menu(self.mapToGlobal(pos))

    def _open_menu_here(self) -> None:
        self._open_menu(self.mapToGlobal(self.rect().bottomLeft()))

    def _open_menu(self, global_pos) -> None:
        menu = QMenu(self)
        current = self._override
        for tier, key in (
            (TAU_WIDE, "condition_tau_wide"),
            (TAU_DEFAULT, "condition_tau_default"),
            (TAU_STRICT, "condition_tau_strict"),
        ):
            action = menu.addAction(str(self._texts.get(key) or tier))
            action.setCheckable(True)
            action.setChecked(current == tier)
            action.triggered.connect(lambda _checked=False, chosen=tier: self.override_requested.emit(self._index, chosen))
        clear = menu.addAction(str(self._texts.get("condition_override_clear") or ""))
        clear.setEnabled(current in _TIERS)
        clear.triggered.connect(lambda: self.override_requested.emit(self._index, ""))
        menu.exec(global_pos)


class ConditionBar(QWidget):
    """Chips, one tightness control, and the empty-state relax actions."""

    remove_requested = Signal(int)
    override_requested = Signal(int, str)
    global_tau_changed = Signal(str)
    restore_requested = Signal()
    relax_requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ConditionBar")
        self.setFixedHeight(_BAR_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._texts: dict = {}
        self._layers: list[dict] = []
        self._global_tau = TAU_DEFAULT
        self._diagnosis = None
        self._settings_stale = False
        self._syncing = False
        self._embedded = False
        self._chips: list[ConditionChip] = []

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self.leading = QWidget()
        self.leading.setObjectName("ConditionChipHost")
        self.leading.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._chip_layout = QHBoxLayout(self.leading)
        self._chip_layout.setContentsMargins(0, 0, 0, 0)
        self._chip_layout.setSpacing(4)
        self._chip_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(self.leading, 0)

        self.trailing = QWidget()
        self.trailing.setObjectName("ConditionTrailing")
        self.trailing.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        trail = QHBoxLayout(self.trailing)
        trail.setContentsMargins(0, 0, 0, 0)
        trail.setSpacing(6)

        self._tau_segment = QFrame()
        self._tau_segment.setObjectName("SearchModeSegment")
        tau_row = QHBoxLayout(self._tau_segment)
        tau_row.setContentsMargins(2, 2, 2, 2)
        tau_row.setSpacing(2)
        self._tau_group = QButtonGroup(self)
        self._tau_group.setExclusive(True)
        self._tau_buttons = {}
        for tier in _TIERS:
            button = QPushButton()
            set_button_role(button, "GhostButton", chrome="modeSegment")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, chosen=tier: self._emit_global_tau(chosen))
            self._tau_group.addButton(button)
            self._tau_buttons[tier] = button
            tau_row.addWidget(button)
        trail.addWidget(self._tau_segment, 0)

        self.btn_restore = QPushButton()
        set_button_role(self.btn_restore, "GhostButton")
        self.btn_restore.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_restore.setFixedHeight(26)
        self.btn_restore.clicked.connect(self.restore_requested.emit)
        self.btn_restore.hide()
        trail.addWidget(self.btn_restore, 0)

        self._relax_host = QWidget()
        self._relax_host.setObjectName("ConditionRelaxHost")
        relax_row = QHBoxLayout(self._relax_host)
        relax_row.setContentsMargins(0, 0, 0, 0)
        relax_row.setSpacing(6)
        self._relax_layout = relax_row
        self._relax_buttons: list[QPushButton] = []
        trail.addWidget(self._relax_host, 0)
        self.leading.hide()
        self.trailing.hide()
        self.hide()

    def set_embedded(self, embedded: bool) -> None:
        """The query field owns the chip row. This shell stays hidden so it does not open its own window."""
        self._embedded = bool(embedded)
        if self._embedded:
            self.hide()

    def set_texts(self, texts: dict) -> None:
        self._texts = dict(texts or {})
        self._tau_segment.setToolTip(str(self._texts.get("condition_tau_tip") or ""))
        self.btn_restore.setText(str(self._texts.get("condition_restore") or ""))
        self.btn_restore.setToolTip(str(self._texts.get("condition_restore_tip") or ""))
        for tier, key in (
            (TAU_WIDE, "condition_tau_wide_short"),
            (TAU_DEFAULT, "condition_tau_default_short"),
            (TAU_STRICT, "condition_tau_strict_short"),
        ):
            button = self._tau_buttons[tier]
            button.setText(str(self._texts.get(key) or ""))
            button.setToolTip(str(self._texts.get(key.replace("_short", "")) or ""))
        self.set_state(
            layers=self._layers,
            global_tau=self._global_tau,
            diagnosis=self._diagnosis,
            settings_stale=self._settings_stale,
        )

    def set_state(self, *, layers, global_tau: str, diagnosis, settings_stale: bool = False) -> None:
        self._layers = [dict(item) for item in layers or []]
        self._global_tau = str(global_tau or TAU_DEFAULT)
        if self._global_tau not in TAU_QUANTILE_SAFE:
            self._global_tau = TAU_DEFAULT
        self._diagnosis = diagnosis
        self._settings_stale = bool(settings_stale)
        self._rebuild_chips()
        self._sync_tau()
        self._rebuild_relax()
        has_override = any(str(item.get("override") or "") in _TIERS for item in self._layers)
        active = bool(self._layers)
        self.btn_restore.setVisible(active and has_override)
        self.leading.setVisible(active)
        self.trailing.setVisible(active)
        if self._embedded:
            self.hide()
        else:
            self.setVisible(active)
        self._sync_placeholder()

    def _sync_placeholder(self) -> None:
        """The hint stays until a condition is in the box. Typing still hides it on its own."""
        field = self.parent()
        editor = getattr(field, "editor", None)
        if editor is None or not hasattr(editor, "setPlaceholderText"):
            return
        hint = str(getattr(field, "_placeholder", "") or "")
        stale = str(self._texts.get("condition_settings_stale") or "").strip()
        if self._layers and self._settings_stale and stale:
            editor.setPlaceholderText(stale)
            return
        editor.setPlaceholderText("" if self._layers else hint)

    def _emit_global_tau(self, tier: str) -> None:
        if self._syncing:
            return
        self.global_tau_changed.emit(tier)

    def _sync_tau(self) -> None:
        button = self._tau_buttons.get(self._global_tau) or self._tau_buttons[TAU_DEFAULT]
        self._syncing = True
        try:
            button.setChecked(True)
        finally:
            self._syncing = False

    def _rebuild_chips(self) -> None:
        while self._chip_layout.count():
            item = self._chip_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        self._chips = []
        stale_tip = str(self._texts.get("condition_settings_stale") or "").strip()
        stale_mark = str(self._texts.get("condition_settings_stale_mark") or "⚠")
        for index, layer in enumerate(self._layers):
            override = str(layer.get("override") or "")
            mark = ""
            if override in _TIERS:
                mark = str(self._texts.get(f"condition_tau_{override}_short") or "")
            is_anchor = bool(layer.get("anchor"))
            if is_anchor and self._settings_stale:
                mark = stale_mark
            chip = ConditionChip(
                index,
                str(layer.get("text") or ""),
                override=override if override in _TIERS else "",
                mark=mark,
                texts=self._texts,
                anchor=is_anchor,
            )
            chip.setProperty("stale", "true" if is_anchor and self._settings_stale else "false")
            if is_anchor and self._settings_stale and stale_tip:
                chip.setToolTip(stale_tip)
                label = chip.findChild(QLabel, "ConditionChipLabel")
                if label is not None:
                    label.setToolTip(stale_tip)
            chip.remove_requested.connect(self.remove_requested.emit)
            chip.override_requested.connect(self._forward_override)
            self._chip_layout.addWidget(chip, 0, Qt.AlignmentFlag.AlignVCenter)
            self._chips.append(chip)

    def _forward_override(self, index: int, tier: str) -> None:
        self.override_requested.emit(int(index), str(tier or ""))

    def _rebuild_relax(self) -> None:
        while self._relax_layout.count():
            item = self._relax_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        self._relax_buttons = []
        diagnosis = self._diagnosis or {}
        if not self._layers or not diagnosis:
            self._relax_host.hide()
            return
        left = diagnosis.get("left")
        right = diagnosis.get("right")
        targets = []
        if isinstance(left, int) and isinstance(right, int):
            targets = [left, right]
        elif isinstance(left, int):
            targets = [left]
        elif self._layers:
            targets = [len(self._layers) - 1]
        template = str(self._texts.get("condition_relax") or "")
        for index in targets:
            if not 0 <= int(index) < len(self._layers):
                continue
            name = str(self._layers[int(index)].get("text") or "")
            button = QPushButton(template.format(name=name) if template else name)
            set_button_role(button, "GhostButton")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedHeight(26)
            button.clicked.connect(lambda _checked=False, chosen=int(index): self.relax_requested.emit(chosen))
            self._relax_layout.addWidget(button)
            self._relax_buttons.append(button)
        self._relax_host.setVisible(bool(self._relax_buttons))


class TextQueryField(QFrame):
    """The text box. Condition chips sit in the field, left of the caret."""

    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.setObjectName("TextQueryField")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.editor = editor
        editor.setProperty("embedded", True)
        repolish_widget(editor)
        self.condition_bar = ConditionBar(self)
        self.condition_bar.set_embedded(True)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 0, 6, 0)
        row.setSpacing(6)
        row.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.condition_bar.leading, 0)
        row.addWidget(editor, 1)
        row.addWidget(self.condition_bar.trailing, 0)
        editor.installEventFilter(self)
        self._placeholder = ""

    def set_placeholder(self, text: str) -> None:
        self._placeholder = str(text or "")
        self.condition_bar._sync_placeholder()

    def eventFilter(self, watched, event):  # noqa: N802
        if watched is self.editor and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.setProperty("focused", event.type() == QEvent.Type.FocusIn)
            repolish_widget(self)
        return False

    def mousePressEvent(self, event):  # noqa: N802
        self.editor.setFocus()
        super().mousePressEvent(event)


TAU_QUANTILE_SAFE = {TAU_WIDE, TAU_DEFAULT, TAU_STRICT}
