"""Settings controls: path field, on/off switch, and the two-column card layout."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.app.logging_utils import display_home_path
from ui.widgets.layout import COMPONENT_SIZES
from ui.widgets.styles import theme_color_map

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


class _SettingsColumns(QWidget):
    """Two card columns on a wide settings page; one column when the page is narrow."""

    _SPLIT_AT = 880

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SettingsColumns")
        self._left_cards: list[QWidget] = []
        self._right_cards: list[QWidget] = []
        self._order: list[QWidget] = []
        self._wide = True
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


def _compact_action_button(button: QPushButton) -> None:
    """Keep a settings action at its text width instead of stretching with the row."""
    button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    button.setMinimumHeight(COMPONENT_SIZES["text_button_height"])


class ToggleSwitch(QCheckBox):
    """On/off switch that still speaks the combo API the settings form already uses."""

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

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        dark = True
        app = QApplication.instance()
        if app is not None and app.property("videoseek_is_dark") is not None:
            dark = bool(app.property("videoseek_is_dark"))
        else:
            window = self.window()
            if window is not None and hasattr(window, "is_dark_mode"):
                dark = bool(window.is_dark_mode)
        colors = theme_color_map(dark)
        track = QColor(str(colors["ACCENT"] if self.isChecked() else colors["LINE_STRONG"]))
        knob = QColor(str(colors["INVERSE_TEXT"]))
        if not self.isEnabled():
            track = QColor(str(colors["MUTED"]))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        bounds = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setBrush(track)
        painter.drawRoundedRect(bounds, bounds.height() / 2, bounds.height() / 2)
        diameter = bounds.height() - 4
        x = bounds.right() - diameter - 2 if self.isChecked() else bounds.left() + 2
        painter.setBrush(knob)
        painter.drawEllipse(QRectF(x, bounds.top() + 2, diameter, diameter))
        painter.end()


class RightAlignedButtonRow(QWidget):
    """Right-aligned buttons that wrap onto another line instead of clipping."""

    def __init__(self, buttons, parent=None):
        super().__init__(parent)
        self._buttons = list(buttons)
        self._gap = 6
        for button in self._buttons:
            button.setParent(self)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 — Qt API
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 — Qt API
        return self._place(width, apply=False)

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().resizeEvent(event)
        self._place(self.width(), apply=True)

    def showEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().showEvent(event)
        self._place(self.width(), apply=True)

    def relayout(self) -> None:
        self._place(self.width(), apply=True)
        self.updateGeometry()

    def content_width(self) -> int:
        if not self._buttons:
            return 0
        left = min(button.geometry().x() for button in self._buttons)
        right = max(button.geometry().x() + button.geometry().width() for button in self._buttons)
        return max(0, right - left)

    def _place(self, width: int, *, apply: bool) -> int:
        gap = self._gap
        lines: list[list[tuple[QPushButton, int, int]]] = []
        current: list[tuple[QPushButton, int, int]] = []
        used = 0
        limit = max(0, int(width))
        for button in self._buttons:
            hint = button.sizeHint()
            button_w = max(hint.width(), button.minimumSizeHint().width())
            button_h = max(hint.height(), button.minimumHeight(), 1)
            extra = button_w if not current else gap + button_w
            if current and limit > 0 and used + extra > limit:
                lines.append(current)
                current = [(button, button_w, button_h)]
                used = button_w
            else:
                current.append((button, button_w, button_h))
                used += extra
        if current:
            lines.append(current)
        if not lines:
            if apply and self.minimumHeight() != 0:
                self.setMinimumHeight(0)
            return 0
        height = 0
        y = 0
        for line in lines:
            line_h = max(item[2] for item in line)
            if apply:
                total = sum(item[1] for item in line) + gap * (len(line) - 1)
                x = max(0, limit - total)
                for button, button_w, button_h in line:
                    button.setGeometry(x, y + (line_h - button_h) // 2, button_w, button_h)
                    button.show()
                    x += button_w + gap
            y += line_h
            height += line_h
            if line is not lines[-1]:
                y += gap
                height += gap
        if apply and self.minimumHeight() != height:
            self.setMinimumHeight(height)
        return height

