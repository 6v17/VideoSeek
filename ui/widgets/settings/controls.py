"""Settings controls: path field, on/off switch, and the two-column card layout."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.app.logging_utils import display_home_path
from ui.dialogs.shell import VSDialogShell
from ui.widgets.layout import COMPONENT_SIZES
from ui.widgets.search_result_delegates import paint_action_disclosure

class _SettingsStatusLabel(QLabel):
    """One line beside Save. A longer result is already shown in the save dialog."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SettingsActionStatus")
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setWordWrap(False)
        self.setMinimumWidth(0)
        self._full = ""
        self.hide()

    def setText(self, text: str) -> None:  # noqa: N802 — Qt API
        self._full = str(text or "")
        self.setToolTip(self._full)
        self.setVisible(bool(self._full.strip()))
        self._elide()

    def text(self) -> str:  # noqa: N802 — Qt API
        return self._full

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().resizeEvent(event)
        self._elide()

    def _single_line(self) -> str:
        return " ".join(part.strip() for part in self._full.splitlines() if part.strip())

    def _elide(self) -> None:
        single = self._single_line()
        width = max(0, int(self.width()) - 8)
        if width <= 1:
            super().setText(single)
            return
        shown = self.fontMetrics().elidedText(single, Qt.TextElideMode.ElideRight, width)
        super().setText(shown)


class ElidedPathEdit(QLineEdit):
    """Show a long path with a middle ellipsis. ``text()`` stays the full path."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full = ""
        self._applying = False
        self.textChanged.connect(self._remember_edit)

    def setText(self, text: str) -> None:  # noqa: N802
        new = "" if text is None else str(text)
        changed = new != self._full
        self._full = new
        self.setToolTip(self._full)
        self._applying = True
        self.blockSignals(True)
        if self.hasFocus():
            super().setText(self._full)
        else:
            self._paint_elided()
        self.blockSignals(False)
        self._applying = False
        if changed:
            self.textChanged.emit(self._full)

    def text(self) -> str:  # noqa: N802
        if self.hasFocus():
            return super().text()
        return self._full

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if not self.hasFocus():
            self._paint_elided()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self.hasFocus():
            self._paint_elided()

    def focusInEvent(self, event) -> None:  # noqa: N802
        self._applying = True
        self.blockSignals(True)
        super().setText(self._full)
        self.blockSignals(False)
        self._applying = False
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self._full = super().text()
        self.setToolTip(self._full)
        super().focusOutEvent(event)
        self._paint_elided()

    def _remember_edit(self, value: str) -> None:
        if self._applying or not self.hasFocus():
            return
        self._full = value
        self.setToolTip(self._full)

    def _paint_elided(self) -> None:
        width = max(48, self.contentsRect().width() - 8)
        shown = self.fontMetrics().elidedText(
            display_home_path(self._full),
            Qt.TextElideMode.ElideMiddle,
            width,
        )
        if super().text() == shown:
            return
        self._applying = True
        self.blockSignals(True)
        super().setText(shown)
        self.blockSignals(False)
        self._applying = False

    def attach_browse(self, trigger) -> None:
        """Trailing folder icon. The path stays editable; the icon opens the picker."""
        icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon)
        action = self.addAction(icon, QLineEdit.ActionPosition.TrailingPosition)
        action.triggered.connect(trigger)
        for button in self.findChildren(QToolButton):
            if not str(button.objectName() or "").strip():
                button.setObjectName("PathBrowseButton")


class _ViewportWidthScrollArea(QScrollArea):
    """Vertical-only scroll: pin content width to the viewport.

    Otherwise a tall settings form's horizontal sizeHint can exceed the viewport;
    with the horizontal bar disabled, right-edge controls (Diagnostics / Refresh)
    get clipped even when a right margin is present.
    """

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._pin_content_width()

    def showEvent(self, event):
        super().showEvent(event)
        self._pin_content_width()

    def _pin_content_width(self) -> None:
        content = self.widget()
        if content is None:
            return
        width = int(self.viewport().width())
        if width <= 0:
            return
        if content.minimumWidth() != 0:
            content.setMinimumWidth(0)
        if content.width() != width:
            content.setFixedWidth(width)


# One width for every text box and dropdown. Long option text stays inside the box.
_FIELD_WIDTH = 200
# Narrow two-column rows used to shrink this to 120, which clips the sampling
# button (its size hint is about 150). Labels wrap instead.
_FIELD_MIN = 160
_LABEL_WIDTH = 180
# Never narrower than this. The real floor is the longest label's text.
_LABEL_MIN = 88
_ACTION_OVERFLOW_NAME = "SettingsActionOverflow"


class _SettingsColumns(QWidget):
    """Two card columns on a wide settings page; one column when the page is narrow."""

    # 1920x1080 at 150% is about 1280 logical pixels. After the sidebar that
    # is still two columns. Button height is locked separately; do not raise
    # this just to hide the action buttons.
    _SPLIT_AT = 880

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SettingsColumns")
        self._left_cards: list[QWidget] = []
        self._right_cards: list[QWidget] = []
        self._order: list[QWidget] = []
        self._wide = True
        self._field_width_applied = _FIELD_WIDTH
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(int(COMPONENT_SIZES["card_gap"]))
        self.left_column = QWidget()
        self.right_column = QWidget()
        self.left_column.setObjectName("SettingsColumn")
        self.right_column.setObjectName("SettingsColumn")
        self._left_layout = QVBoxLayout(self.left_column)
        self._right_layout = QVBoxLayout(self.right_column)
        for layout in (self._left_layout, self._right_layout):
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(int(COMPONENT_SIZES["card_gap"]))
            layout.addStretch(1)
        for column in (self.left_column, self.right_column):
            column.setMinimumWidth(0)
            column.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        root.addWidget(self.left_column, 1)
        root.addWidget(self.right_column, 1)

    def set_columns(self, left: list[QWidget], right: list[QWidget], order: list[QWidget]) -> None:
        self._left_cards = list(left)
        self._right_cards = list(right)
        self._order = list(order)
        self._apply(self._wide)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        wide = self.width() >= self._SPLIT_AT
        if wide != self._wide:
            self._wide = wide
            self._apply(wide)
        self.fit_labels()

    def fit_labels(self) -> None:
        """Keep two columns on a 1920x1080 window.

        The label stays wide enough to read on one line, then the value stays
        at least 160px. Action buttons give up the rest and fold into ⋯.
        """
        labels = [label for label in self.findChildren(QLabel) if label.property("settingLabel")]
        if not labels or self.left_column.width() <= 0:
            return
        action_width = 0
        for button in self.findChildren(QPushButton):
            if str(button.property("chrome") or "") != "settingsRow":
                continue
            row = button.parentWidget()
            while row is not None and not isinstance(row, SettingValueRow):
                row = row.parentWidget()
            if not isinstance(row, SettingValueRow) or row.actions is None:
                continue
            action_width = max(action_width, _action_reserve(row.actions))
        containers = [
            container
            for container in self.findChildren(QWidget, "SettingRowContainer")
            if isinstance(container.layout(), QGridLayout)
        ]
        spacing = 16
        if containers:
            horizontal = containers[0].layout().horizontalSpacing()
            if horizontal >= 0:
                spacing = horizontal
        inner = self.left_column.width() - 32
        row_gap = 8
        label_width = _LABEL_WIDTH
        field_width = _FIELD_WIDTH
        action_budget = action_width
        # 88 is only the backstop. "Embedding 批" is wider than that in this font,
        # so the column follows the longest label instead of wrapping it.
        needed = _LABEL_MIN
        for label in labels:
            text = label.text()
            if text:
                needed = max(needed, label.fontMetrics().horizontalAdvance(text) + 2)
        needed = min(_LABEL_WIDTH, needed)
        comfort = min(_LABEL_WIDTH, max(needed, 96))

        def fits(label: int, field: int, actions: int) -> bool:
            return label + spacing + actions + row_gap + field <= inner

        if action_width and not fits(label_width, field_width, action_width):
            room = inner - spacing - row_gap - action_width
            if room - _FIELD_WIDTH >= comfort:
                label_width = min(_LABEL_WIDTH, room - _FIELD_WIDTH)
            elif room - comfort >= _FIELD_MIN:
                label_width = comfort
                field_width = room - comfort
            elif room - needed >= _FIELD_MIN:
                label_width = needed
                field_width = room - needed
            else:
                # Label and value are the anchors. The buttons fold to fit.
                label_width = needed
                field_width = _FIELD_MIN
                action_budget = max(0, inner - spacing - row_gap - label_width - field_width)
        self._constrain_action_budget(action_budget)
        already = (
            labels[0].width() == label_width
            and all(container.layout().columnMinimumWidth(0) == label_width for container in containers)
            and self._field_width_applied == field_width
        )
        if already:
            return
        self._field_width_applied = field_width
        for label in labels:
            label.setFixedWidth(label_width)
        for container in containers:
            container.layout().setColumnMinimumWidth(0, label_width)
        self._apply_field_width(field_width)

    def _apply_field_width(self, width: int) -> None:
        for row in self.findChildren(SettingValueRow):
            if row.field_box is not None:
                row.field_box.setFixedWidth(width)
                continue
            for field in row.fields:
                if isinstance(field, ToggleSwitch):
                    continue
                field.setFixedWidth(width)

    def _constrain_action_budget(self, budget: int) -> None:
        for row in self.findChildren(SettingValueRow):
            if row.actions is not None:
                _fit_action_group(row.actions, budget)

    def _apply(self, wide: bool) -> None:
        self._take_cards()
        if wide:
            self.right_column.show()
            self._place(self._left_layout, self._left_cards)
            self._place(self._right_layout, self._right_cards)
            return
        self.right_column.hide()
        self._place(self._left_layout, self._order)

    def _take_cards(self) -> None:
        for layout in (self._left_layout, self._right_layout):
            while layout.count() > 1:
                item = layout.takeAt(0)
                widget = item.widget() if item is not None else None
                if widget is not None:
                    widget.setParent(self)

    def _place(self, layout: QVBoxLayout, cards: list[QWidget]) -> None:
        for card in cards:
            layout.insertWidget(layout.count() - 1, card)


class SettingValueRow(QWidget):
    """One settings value line, right edge aligned with the other fields.

    Extra widgets sit on that same right edge. Pass ``actions`` plus
    ``disclosure=True`` when those widgets open from the circle chevron:
    actions on the left, chevron and field inside the fixed field width.
    """

    def __init__(self, *fields, actions: QWidget | None = None, disclosure: bool = False, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.fields = list(fields)
        self.actions = actions
        self.disclosure: ModelProfileDisclosure | None = None
        self.field_box: QWidget | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addStretch(1)
        if actions is not None:
            actions.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            layout.addWidget(actions, 0, Qt.AlignmentFlag.AlignVCenter)
            actions.hide()
        if disclosure:
            field = fields[0]
            self.disclosure = ModelProfileDisclosure(self)
            self.disclosure.clicked.connect(self.toggle)
            box = QWidget()
            box.setFixedWidth(_FIELD_WIDTH)
            box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self.field_box = box
            box_layout = QHBoxLayout(box)
            box_layout.setContentsMargins(0, 0, 0, 0)
            box_layout.setSpacing(8)
            box_layout.addWidget(self.disclosure, 0, Qt.AlignmentFlag.AlignVCenter)
            self.relax_field()
            box_layout.addWidget(field, 1)
            layout.addWidget(box, 0, Qt.AlignmentFlag.AlignVCenter)
        else:
            for field in fields:
                layout.addWidget(field, 0, Qt.AlignmentFlag.AlignVCenter)

    def relax_field(self) -> None:
        """Let the field fill the fixed box after a later setFixedWidth."""
        if self.disclosure is None or not self.fields:
            return
        field = self.fields[0]
        field.setMinimumWidth(0)
        field.setMaximumWidth(16777215)
        field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def toggle(self) -> None:
        self.set_expanded(self.actions is None or not self.actions.isVisible())

    def set_expanded(self, expanded: bool) -> None:
        if self.actions is None:
            return
        expanded = bool(expanded)
        self.actions.setVisible(expanded)
        if self.disclosure is not None:
            self.disclosure.set_expanded(expanded)

    def set_disclosure_visible(self, visible: bool) -> None:
        if self.disclosure is None:
            return
        self.disclosure.setVisible(bool(visible))
        if not visible:
            self.set_expanded(False)


def _is_action_overflow(widget: QWidget) -> bool:
    return widget.objectName() == _ACTION_OVERFLOW_NAME


def _action_reserve(group: QWidget) -> int:
    """Width the row must keep for the buttons that open beside one field.

    A share row stacks alternative panels in one group. Only one panel is
    open, so reserve the wider panel, not the sum. Buttons folded into ⋯
    still count: the budget is the full row, not whichever suffix is hidden.
    """
    layout = group.layout()
    if layout is None:
        return 0
    gap = layout.spacing() if layout.spacing() >= 0 else 6
    panels: list[int] = []
    leaves: list[int] = []
    for index in range(layout.count()):
        item = layout.itemAt(index)
        child = item.widget() if item is not None else None
        if child is None or _is_action_overflow(child):
            continue
        nested = child.layout()
        if nested is not None and not isinstance(child, QPushButton):
            if not child.isHidden():
                panels.append(_action_reserve(child))
            continue
        leaves.append(child.sizeHint().width())
    if panels:
        return max(panels)
    if not leaves:
        return 0
    return sum(leaves) + gap * (len(leaves) - 1)


def _overflow_button(group: QWidget) -> QPushButton:
    button = getattr(group, "_action_overflow", None)
    if button is not None:
        return button
    button = QPushButton(group)
    button.setObjectName(_ACTION_OVERFLOW_NAME)
    button.setText("⋯")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    _compact_action_button(button)
    button.setProperty("rowAction", True)
    style = button.style()
    if style is not None:
        style.unpolish(button)
        style.polish(button)
    layout = group.layout()
    if layout is not None:
        layout.addWidget(button)
    button.hide()
    group._action_overflow = button
    return button


def _fit_action_group(group: QWidget, budget: int) -> None:
    """Keep the buttons that fit. The rest open from ⋯ on the same row."""
    layout = group.layout()
    if layout is None:
        return
    gap = layout.spacing() if layout.spacing() >= 0 else 6
    panels: list[QWidget] = []
    leaves: list[QWidget] = []
    for index in range(layout.count()):
        item = layout.itemAt(index)
        child = item.widget() if item is not None else None
        if child is None or _is_action_overflow(child):
            continue
        nested = child.layout()
        if nested is not None and not isinstance(child, QPushButton):
            panels.append(child)
            continue
        leaves.append(child)
    for panel in panels:
        if not panel.isHidden():
            _fit_action_group(panel, budget)
    buttons = [widget for widget in leaves if isinstance(widget, QPushButton)]
    fixed = [widget for widget in leaves if not isinstance(widget, QPushButton)]
    if not buttons:
        return
    natural = _action_reserve(group)
    overflow = _overflow_button(group)
    if natural <= max(0, budget):
        for button in buttons:
            button.show()
        for widget in fixed:
            widget.show()
        overflow.hide()
        overflow.setMenu(None)
        return
    fixed_width = sum(widget.sizeHint().width() for widget in fixed)
    if fixed:
        fixed_width += gap * len(fixed)
    overflow_w = max(28, overflow.sizeHint().width())
    limit = max(0, budget - fixed_width - overflow_w - gap)
    used = 0
    keep: list[QPushButton] = []
    for button in buttons:
        width = button.sizeHint().width()
        step = width if not keep else gap + width
        if used + step <= limit:
            keep.append(button)
            used += step
            continue
        break
    rest = buttons[len(keep) :]
    for button in keep:
        button.show()
    for widget in fixed:
        widget.show()
    menu = QMenu(overflow)
    labels: list[str] = []
    for button in rest:
        button.hide()
        label = button.text().strip() or button.toolTip().strip() or button.accessibleName().strip()
        labels.append(label or "…")
        action = menu.addAction(labels[-1])
        action.triggered.connect(lambda _checked=False, target=button: target.click())
    overflow.setMenu(menu)
    overflow.setToolTip("\n".join(label for label in labels if label))
    overflow.show()


def setting_action_group(*widgets: QWidget) -> QWidget:
    """Buttons or panels that sit in a SettingValueRow's action slot."""
    group = QWidget()
    group.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
    # The style's sizeHint is shorter than the locked button height, so the
    # group would clip the buttons unless its own minimum matches them.
    group.setMinimumHeight(int(COMPONENT_SIZES["text_button_height"]))
    layout = QHBoxLayout(group)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    for widget in widgets:
        widget.setProperty("rowAction", True)
        widget.setMinimumWidth(0)
        style = widget.style()
        if style is not None:
            style.unpolish(widget)
            style.polish(widget)
        layout.addWidget(widget)
    return group


class ModelProfileDisclosure(QToolButton):
    """Same circle chevron the result list paints. It only toggles; it is not a combo arrow."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SettingDisclosure")
        self.setAutoRaise(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedSize(32, 32)
        self._expanded = False

    def set_expanded(self, expanded: bool) -> None:
        expanded = bool(expanded)
        if self._expanded == expanded:
            return
        self._expanded = expanded
        self.update()

    def is_expanded(self) -> bool:
        return self._expanded

    def paintEvent(self, event) -> None:  # noqa: N802 — Qt API
        del event
        painter = QPainter(self)
        paint_action_disclosure(painter, self.rect(), expanded=self._expanded)
        painter.end()


def _compact_action_button(button: QPushButton) -> None:
    """Keep a settings action at the field height and its own text width.

    A later ``set_button_role`` without chrome clears this. Call it after the role.
    Icon chrome (the pencil) keeps its own square size.
    """
    button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    chrome = str(button.property("chrome") or "").strip()
    if chrome in {"", "settingsRow"}:
        button.setFixedHeight(int(COMPONENT_SIZES["text_button_height"]))
        button.setProperty("chrome", "settingsRow")
        style = button.style()
        if style is not None:
            style.unpolish(button)
            style.polish(button)


class _DrillHeader(QWidget):
    """Full-width hit target. Child labels ignore the mouse so the row gets the click."""

    def __init__(self, on_click, parent=None):
        super().__init__(parent)
        self._on_click = on_click
        self.setObjectName("SettingsDrillHeader")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(56)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 — Qt API
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._on_click()
        super().mouseReleaseEvent(event)


class SettingsDrillDialog(VSDialogShell):
    """Clash-style settings dialog: the row stays one line; the fields open here."""

    def __init__(self, parent=None):
        super().__init__(parent, minimum_width=520)
        self.setObjectName("SettingsDrillDialog")
        self._footer.hide()
        host = QWidget(self)
        self.form = QGridLayout(host)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setHorizontalSpacing(16)
        self.form.setVerticalSpacing(20)
        self.form.setColumnMinimumWidth(0, 180)
        self.form.setColumnStretch(0, 0)
        self.form.setColumnStretch(1, 1)
        self.content_layout.addWidget(host)


class SettingsDrillRow(QWidget):
    """One settings row: label, current value, ›. Click opens a dialog.

    ``on_click(row)`` replaces the built-in dialog (plugin rows open their own).
    """

    def __init__(self, parent=None, *, on_click=None):
        super().__init__(parent)
        self.setObjectName("SettingsDrillRow")
        self._value_full = ""
        self._on_click = on_click

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.header = _DrillHeader(self._handle_click, self)
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(8)

        self.label = QLabel(self.header)
        self.label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.value = QLabel(self.header)
        self.value.setObjectName("SettingsDrillValue")
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.value.setMinimumWidth(0)
        self.chevron = QLabel("›", self.header)
        self.chevron.setObjectName("SettingsDrillChevron")
        self.chevron.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.chevron.setFixedWidth(24)
        for child in (self.label, self.value, self.chevron):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        header_layout.addWidget(self.label, 0)
        header_layout.addWidget(self.value, 1)
        header_layout.addWidget(self.chevron, 0)
        root.addWidget(self.header)

        self.dialog = SettingsDrillDialog(self)
        self.form = self.dialog.form

    def set_label(self, text: str) -> None:
        label = str(text or "")
        self.label.setText(label)
        self.dialog.set_title(label)

    def set_value(self, text: str) -> None:
        self._value_full = str(text or "")
        self.value.setToolTip(self._value_full)
        self._elide_value()

    def value_text(self) -> str:
        return self._value_full

    def _handle_click(self) -> None:
        if callable(self._on_click):
            self._on_click(self)
            return
        self.open_dialog()

    def open_dialog(self) -> None:
        self.dialog.set_title(self.label.text())
        host = self.window()
        self.dialog.adjustSize()
        if host is not None:
            frame = self.dialog.frameGeometry()
            frame.moveCenter(host.frameGeometry().center())
            self.dialog.move(frame.topLeft())
        self.dialog.open()

    def close_dialog(self) -> None:
        self.dialog.close()

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().resizeEvent(event)
        self._elide_value()

    def showEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().showEvent(event)
        self._elide_value()

    def _elide_value(self) -> None:
        width = max(24, int(self.value.width()) - 4)
        shown = self.value.fontMetrics().elidedText(
            self._value_full,
            Qt.TextElideMode.ElideMiddle,
            width,
        )
        if self.value.text() != shown:
            self.value.setText(shown)


class ToggleSwitch(QCheckBox):
    """A checkbox whose indicator is the whole switch. The settings form still uses the combo API."""

    currentIndexChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ToggleSwitch")
        self.setText("")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(44, 24)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._items: list[tuple[str, object]] = []
        self._index = -1
        self.toggled.connect(self._on_toggled)

    def addItem(self, text: str, userData=None) -> None:  # noqa: N802 — combo API
        self._items.append((str(text or ""), userData))

    def clear(self) -> None:  # noqa: N802 — combo API
        self._items.clear()
        self._index = -1

    def count(self) -> int:
        return len(self._items)

    def findData(self, data) -> int:  # noqa: N802 — combo API
        for index, (_text, item) in enumerate(self._items):
            if type(item) is bool or type(data) is bool:
                if type(item) is bool and type(data) is bool and item is data:
                    return index
                continue
            if item == data:
                return index
        return -1

    def currentIndex(self) -> int:  # noqa: N802 — combo API
        return self._index

    def currentData(self):  # noqa: N802 — combo API
        if 0 <= self._index < len(self._items):
            return self._items[self._index][1]
        return None

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802 — combo API
        index = int(index)
        if not 0 <= index < len(self._items):
            return
        changed = index != self._index
        self._index = index
        checked = bool(self._items[index][1])
        if self.isChecked() != checked:
            blocked = self.signalsBlocked()
            self.blockSignals(True)
            self.setChecked(checked)
            self.blockSignals(blocked)
        self.update()
        if changed and not self.signalsBlocked():
            self.currentIndexChanged.emit(self._index)

    def _on_toggled(self, checked: bool) -> None:
        target = -1
        for index, (_text, data) in enumerate(self._items):
            if type(data) is bool and data is bool(checked):
                target = index
                break
        if target < 0 or target == self._index:
            self.update()
            return
        self._index = target
        self.currentIndexChanged.emit(target)

