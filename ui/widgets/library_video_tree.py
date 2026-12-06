"""Library page video trees: collapsible per-library cards with virtualized lists.

Designed for large libraries (10k+ videos): library headers are cheap; video rows
use QTableView + model (only visible rows are realized). Bodies populate lazily
on expand.
"""

from __future__ import annotations

import os
from collections import defaultdict
from typing import Any, Iterable

from PySide6.QtCore import QAbstractTableModel, QCoreApplication, QEvent, QModelIndex, QRectF, Qt, QSize, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.button_roles import set_button_role
from ui.widgets.layout import COMPONENT_SIZES
from ui.widgets.styles import repolish_widget
from ui.widgets.list_find_bar import (
    ListFindBar,
    ListFindHit,
    clear_find_hit_highlights,
    collect_grouped_find_hits,
    reveal_grouped_find_hit,
)


def toolbar_divider() -> QFrame:
    """Hairline between library toolbar groups. Width comes from the stylesheet."""
    divider = QFrame()
    divider.setObjectName("ToolbarDivider")
    divider.setFrameShape(QFrame.Shape.NoFrame)
    return divider

_COUNT_COL_MIN = 36
_STATUS_COL_MIN = 88
# Badge chrome: horizontal padding (8+8) plus the 1px border, so a 5-digit count is not clipped.
_COUNT_BADGE_CHROME = 22
_STATUS_BADGE_CHROME = 20
_ACTION_COL_MIN = 56
_ROW_HEIGHT = 30


class LibraryEmptyState(QWidget):
    """Icon, one sentence, and the same add action as the toolbar."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("LibraryEmptyState")
        self._target: QPushButton | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 28, 24, 28)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.mark = QLabel()
        self.mark.setObjectName("LibraryEmptyMark")
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint = QLabel()
        self.hint.setObjectName("LibraryEmptyHint")
        self.hint.setWordWrap(True)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.action = QPushButton()
        set_button_role(self.action, "SuccessGhostButton")
        self.action.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action.setMinimumHeight(COMPONENT_SIZES["text_button_height"])
        self.action.setMinimumWidth(120)
        self.action.hide()
        self.action.clicked.connect(self._activate_target)

        layout.addStretch(1)
        layout.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.hint, 0)
        layout.addWidget(self.action, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)

    def set_message(self, text: str) -> None:
        self.hint.setText(text or "")

    def set_action_text(self, text: str) -> None:
        label = str(text or "").strip()
        self.action.setText(label)
        self.action.setVisible(bool(label))

    def bind_target(self, button: QPushButton) -> None:
        if self._target is not None:
            self._target.removeEventFilter(self)
        self._target = button
        button.installEventFilter(self)
        self.action.setEnabled(button.isEnabled())

    def eventFilter(self, watched, event):  # noqa: N802 — Qt API
        if watched is self._target and event.type() == QEvent.Type.EnabledChange:
            self.action.setEnabled(self._target.isEnabled())
        return super().eventFilter(watched, event)

    def showEvent(self, event):  # noqa: N802 — Qt API
        self._paint_mark()
        super().showEvent(event)

    def changeEvent(self, event):  # noqa: N802 — Qt API
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self._paint_mark()
        super().changeEvent(event)

    def _activate_target(self) -> None:
        target = self._target
        if target is None or not target.isEnabled():
            return
        target.click()

    def _paint_mark(self) -> None:
        window = self.window()
        is_dark = bool(getattr(window, "is_dark_mode", True))
        color = QColor("#e6edf3" if is_dark else "#1f2328")
        pixmap = QPixmap(36, 36)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(color, 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(6, 13)
        path.lineTo(6, 28)
        path.lineTo(30, 28)
        path.lineTo(30, 15)
        path.lineTo(16, 15)
        path.lineTo(13, 11)
        path.lineTo(6, 11)
        path.closeSubpath()
        painter.drawPath(path)
        painter.end()
        self.mark.setPixmap(pixmap)
# Before the pane has a height, never stretch a long library to one widget per row.
_UNSIZED_LIST_CAP = _ROW_HEIGHT * 16
_STATUS_READY = QColor("#2ec27e")
_STATUS_PENDING = QColor("#f4c95d")
# Fixable missing vectors — stronger amber so it reads as “needs sync”.
_STATUS_FIX = QColor("#d89b0d")


def viewport_anchor_y(scroll: QScrollArea, anchor: QWidget | None) -> int | None:
    """Viewport y of ``anchor``'s top, or None when it cannot be mapped."""
    if scroll is None or anchor is None or not anchor.isVisible():
        return None
    viewport = scroll.viewport()
    if viewport is None:
        return None
    return int(anchor.mapTo(viewport, anchor.rect().topLeft()).y())


def restore_viewport_anchor(scroll: QScrollArea, anchor: QWidget | None, anchor_y: int | None) -> None:
    """Keep ``anchor`` at ``anchor_y`` after the list gets shorter.

    Collapsing a library shrinks the scroll range. Once the rows fit in the
    pane, Qt clamps the scrollbar to 0 and the whole list drops. Hold the
    header where it was by leaving just enough range for the old offset.
    Extra range is blank space under the last library; scrolling back to the
    top drops it.
    """
    if scroll is None or anchor is None or anchor_y is None or not anchor.isVisible():
        return
    viewport = scroll.viewport()
    host = scroll.widget()
    bar = scroll.verticalScrollBar()
    if viewport is None or host is None or bar is None:
        return
    # Hide/show only dirties the layout. Activate it, then flush the scroll
    # area's posted resize, before reading positions. Otherwise the scrollbar
    # clamp lands on the next turn and the header has already jumped.
    lay = host.layout()
    if lay is not None:
        lay.invalidate()
        lay.activate()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
    now = int(anchor.mapTo(viewport, anchor.rect().topLeft()).y())
    desired = max(0, int(bar.value()) + (now - int(anchor_y)))
    natural_max = max(0, int(host.sizeHint().height()) - int(viewport.height()))
    if desired <= natural_max:
        if host.minimumHeight() > 0:
            host.setMinimumHeight(0)
        desired = min(desired, int(bar.maximum()))
    elif desired != int(bar.value()) or desired > int(bar.maximum()):
        need = int(viewport.height()) + desired
        if int(host.minimumHeight()) != need:
            host.setMinimumHeight(need)
        desired = min(desired, int(bar.maximum()))
    if int(bar.value()) != desired:
        bar.setValue(desired)


def release_collapsed_scroll_pad(host: QWidget | None, value: int, *, restoring: bool) -> None:
    """Drop the blank tail once the user is back at the top."""
    if restoring or host is None or int(value) != 0:
        return
    if host.minimumHeight() > 0:
        host.setMinimumHeight(0)


def expanded_library_list_height(
    *,
    content_height: int,
    viewport_height: int,
    header_height: int,
    body_margin: int = 4,
) -> int:
    """Fit an expanded video list to its rows, and never taller than the visible pane.

    A zero viewport means the pane is not laid out yet. Short lists still show
    every row; a long list stays capped so it is not one giant widget.
    """
    content = max(0, int(content_height))
    if content <= 0:
        return 0
    viewport = int(viewport_height)
    if viewport <= 0:
        return min(content, _UNSIZED_LIST_CAP)
    cap = viewport - max(0, int(header_height)) - max(0, int(body_margin))
    if cap < 1:
        cap = viewport
    return min(content, cap)


def _library_icon_ink(button: QPushButton, option: QStyleOptionButton) -> QColor:
    from PySide6.QtWidgets import QApplication

    from ui.widgets.styles import THEME_COLORS_DARK, THEME_COLORS_LIGHT

    app = QApplication.instance()
    dark = False
    if app is not None:
        dark = app.palette().color(app.palette().ColorRole.Window).lightness() < 128
    colors = THEME_COLORS_DARK if dark else THEME_COLORS_LIGHT
    hovered = bool(option.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_Sunken))
    key = "TEXT" if button.isEnabled() and hovered else "MUTED"
    color = QColor(str(colors.get(key) or "#6b6b6b"))
    if not button.isEnabled():
        color.setAlpha(110)
    return color


def _paint_library_glyph(painter: QPainter, rect, color: QColor, kind: str) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(color, 1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    center = rect.center()
    if kind == "refresh":
        # Same circular-arrow as the preview replay glyph: a wide gap plus a
        # filled head. A near-full ring reads as an empty circle at toolbar size.
        side = float(min(rect.width(), rect.height()))
        scale = side / 28.0
        cx = rect.x() + rect.width() / 2.0
        cy = rect.y() + rect.height() / 2.0
        radius = 5.2 * scale
        pen = QPen(color, max(1.6, 1.7 * scale))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        box = QRectF(cx - radius, cy - radius, radius * 2.0, radius * 2.0)
        ring = QPainterPath()
        ring.arcMoveTo(box, 50)
        ring.arcTo(box, 50, 268)
        painter.strokePath(ring, pen)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        tip = QPainterPath()
        tip.moveTo(cx + 0.2 * scale, cy - 7.0 * scale)
        tip.lineTo(cx + 4.4 * scale, cy - 5.2 * scale)
        tip.lineTo(cx + 0.2 * scale, cy - 3.4 * scale)
        tip.closeSubpath()
        painter.drawPath(tip)
    else:
        left = center.x() - 8
        top = center.y() - 6
        path = QPainterPath()
        path.moveTo(left, top + 4)
        path.lineTo(left, top + 2)
        path.lineTo(left + 6, top + 2)
        path.lineTo(left + 8, top + 4)
        path.lineTo(left + 16, top + 4)
        path.lineTo(left + 16, top + 13)
        path.lineTo(left, top + 13)
        path.closeSubpath()
        painter.drawPath(path)
    painter.restore()


class LibraryIconButton(QPushButton):
    """Icon-only library action. The tooltip keeps the word."""

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self._kind = str(kind or "folder")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if self._kind == "refresh":
            self._apply_refresh_size()

    def _refresh_side(self) -> int:
        """Match the height of a text toolbar button, then stay square."""
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        return max(1, int(QPushButton.sizeHint(self).height()))

    def _apply_refresh_size(self) -> None:
        if self._kind != "refresh" or getattr(self, "_sizing", False):
            return
        self._sizing = True
        try:
            side = self._refresh_side()
            if self.width() != side or self.height() != side or self.minimumHeight() != side:
                self.setFixedSize(side, side)
        finally:
            self._sizing = False

    def sizeHint(self) -> QSize:  # noqa: N802
        if self._kind != "refresh":
            return super().sizeHint()
        if self.minimumHeight() > 0 and self.minimumHeight() == self.maximumHeight():
            side = int(self.minimumHeight())
        else:
            side = max(1, int(QPushButton.sizeHint(self).height()))
        return QSize(side, side)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        if self._kind != "refresh":
            return super().minimumSizeHint()
        return self.sizeHint()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._apply_refresh_size()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange, QEvent.Type.Polish):
            self._apply_refresh_size()

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        option.icon = QIcon()
        self.style().drawControl(QStyle.ControlElement.CE_PushButton, option, painter, self)
        painter.setClipping(False)
        _paint_library_glyph(painter, option.rect, _library_icon_ink(self, option), self._kind)
        painter.end()


class _ClickLabel(QLabel):
    clicked = Signal()

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self._full_text = ""
        # Long library names must shrink so the status/action columns stay on screen.
        self.setMinimumWidth(48)
        self.setText(text)

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        return QSize(48, max(hint.height(), 18))

    def setText(self, text: str) -> None:
        self._full_text = str(text or "")
        self._apply_elide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_elide()

    def _apply_elide(self) -> None:
        full = self._full_text
        width = self.width()
        if width <= 4:
            QLabel.setText(self, full)
            return
        elided = self.fontMetrics().elidedText(
            full, Qt.TextElideMode.ElideMiddle, max(1, width - 4)
        )
        if self.text() != elided:
            QLabel.setText(self, elided)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class LibraryVideoTableModel(QAbstractTableModel):
    """Virtualized video rows: name + status, with check state by video_id."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []
        self._checked: set[str] = set()
        self._video_icon = QIcon()
        self._headers: list[str] = ["", ""]

    def set_video_icon(self, icon: QIcon) -> None:
        self._video_icon = icon

    def set_headers(self, video_text: str = "", status_text: str = "") -> None:
        next_headers = [str(video_text or ""), str(status_text or "")]
        if next_headers == self._headers:
            return
        self._headers = next_headers
        self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, 1)

    def set_rows(
        self,
        rows: list[dict[str, Any]],
        *,
        checked_ids: set[str] | None = None,
        default_on: bool = False,
        preserve_checked: bool = True,
    ) -> None:
        previous = set(self._checked) if preserve_checked else set()
        self.beginResetModel()
        self._rows = list(rows or [])
        if checked_ids is not None:
            valid = {str(r.get("video_id") or "").strip() for r in self._rows}
            self._checked = {vid for vid in checked_ids if vid and vid in valid}
        elif default_on:
            self._checked = {
                str(r.get("video_id") or "").strip()
                for r in self._rows
                if str(r.get("video_id") or "").strip()
            }
        else:
            valid = {str(r.get("video_id") or "").strip() for r in self._rows}
            self._checked = {vid for vid in previous if vid in valid}
        self.endResetModel()

    def clear_rows(self) -> None:
        self.beginResetModel()
        self._rows = []
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 2

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self._headers):
                return self._headers[section]
            return ""
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if section == 1:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def flags(self, index: QModelIndex):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == 0:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._rows):
            return None
        ent = self._rows[row]
        col = index.column()
        video_id = str(ent.get("video_id") or "").strip()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                rel = str(ent.get("video_rel_path") or "").strip().replace("\\", "/")
                name = os.path.basename(rel) if rel else os.path.basename(str(ent.get("video_path") or ""))
                return name or video_id or "?"
            if col == 1:
                return str(ent.get("status_text") or "").strip()
        if role == Qt.ItemDataRole.ToolTipRole:
            if col == 0:
                return str(ent.get("video_path") or "")
            return str(ent.get("status_text") or "").strip()
        if role == Qt.ItemDataRole.DecorationRole and col == 0:
            return self._video_icon
        if role == Qt.ItemDataRole.CheckStateRole and col == 0:
            return Qt.CheckState.Checked if video_id in self._checked else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.TextAlignmentRole and col == 1:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ForegroundRole and col == 1:
            tone = str(ent.get("status_tone") or "").strip().lower()
            if not tone:
                state = str(ent.get("asset_state") or "").strip().lower()
                if state in {"missing_asset", "broken_asset"}:
                    tone = "fix"
                else:
                    tone = "ready" if state == "ready" or ent.get("has_transcript") else "pending"
            if tone == "ready":
                return _STATUS_READY
            if tone == "fix":
                return _STATUS_FIX
            return _STATUS_PENDING
        if role == Qt.ItemDataRole.UserRole:
            return dict(ent)
        if role == Qt.ItemDataRole.UserRole + 1:
            return video_id
        return None

    def setData(self, index: QModelIndex, value, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if not index.isValid() or role != Qt.ItemDataRole.CheckStateRole or index.column() != 0:
            return False
        ent = self._rows[index.row()]
        video_id = str(ent.get("video_id") or "").strip()
        if not video_id:
            return False
        if value == Qt.CheckState.Checked or value == Qt.CheckState.Checked.value:
            self._checked.add(video_id)
        else:
            self._checked.discard(video_id)
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
        return True

    def checked_video_ids(self) -> list[str]:
        order = []
        seen = set()
        for ent in self._rows:
            vid = str(ent.get("video_id") or "").strip()
            if vid and vid in self._checked and vid not in seen:
                order.append(vid)
                seen.add(vid)
        return order

    def checked_entries(self) -> list[dict]:
        wanted = set(self._checked)
        return [dict(ent) for ent in self._rows if str(ent.get("video_id") or "").strip() in wanted]

    def set_all_checked(self, checked: bool) -> None:
        # dataChanged keeps the scroll offset. Resetting the model jumps a long list to row 0.
        if checked:
            self._checked = {
                str(r.get("video_id") or "").strip()
                for r in self._rows
                if str(r.get("video_id") or "").strip()
            }
        else:
            self._checked.clear()
        self._emit_check_state()

    def set_checked_ids(self, video_ids: Iterable[str]) -> None:
        valid = {str(r.get("video_id") or "").strip() for r in self._rows}
        wanted = {str(v).strip() for v in video_ids if str(v).strip() in valid}
        if wanted == self._checked:
            return
        self._checked = wanted
        self._emit_check_state()

    def _emit_check_state(self) -> None:
        if not self._rows:
            return
        self.dataChanged.emit(
            self.index(0, 0),
            self.index(len(self._rows) - 1, 0),
            [Qt.ItemDataRole.CheckStateRole],
        )

    def check_stats(self) -> tuple[int, int]:
        tot = sum(1 for r in self._rows if str(r.get("video_id") or "").strip())
        n = sum(1 for r in self._rows if str(r.get("video_id") or "").strip() in self._checked)
        return n, tot

    def update_status_texts(self, by_video_id: dict[str, str]) -> None:
        if not by_video_id or not self._rows:
            return
        first = last = None
        for i, ent in enumerate(self._rows):
            vid = str(ent.get("video_id") or "").strip()
            if not vid or vid not in by_video_id:
                continue
            ent["status_text"] = by_video_id[vid]
            first = i if first is None else first
            last = i
        if first is not None and last is not None:
            self.dataChanged.emit(
                self.index(first, 1),
                self.index(last, 1),
                [
                    Qt.ItemDataRole.DisplayRole,
                    Qt.ItemDataRole.ToolTipRole,
                    Qt.ItemDataRole.ForegroundRole,
                ],
            )


class _LibraryVideoView(QTableView):
    """Capped, uniform-height video list. The wheel stays here while this list can move."""

    def wheelEvent(self, event):  # noqa: N802 — Qt API
        bar = self.verticalScrollBar()
        before = bar.value() if bar is not None else 0
        super().wheelEvent(event)
        if bar is not None and bar.value() != before:
            event.accept()
            return
        event.ignore()


class _LibBlock:
    __slots__ = (
        "lib_path",
        "lib_cb",
        "model",
        "view",
        "card",
        "body",
        "collapse",
        "count_label",
        "status_label",
        "open_button",
        "entries",
        "populated",
        "expanded",
        "default_on",
        "wanted_ids",
    )

    def __init__(self) -> None:
        self.lib_path = ""
        self.lib_cb: QCheckBox | None = None
        self.model: LibraryVideoTableModel | None = None
        self.view: QTableView | None = None
        self.card: QFrame | None = None
        self.body: QWidget | None = None
        self.collapse: QToolButton | None = None
        self.count_label: QLabel | None = None
        self.status_label: QLabel | None = None
        self.open_button: QPushButton | None = None
        self.entries: list[dict] = []
        self.populated = False
        self.expanded = False
        self.default_on = False
        self.wanted_ids: set[str] = set()


class LibraryGroupedVideoTree(QWidget):
    """Per-library collapsible cards; virtualized checkable video rows."""

    open_library_requested = Signal(str)
    selection_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("LibraryGroupedVideoTree")
        self._silent = False
        self._blocks: list[_LibBlock] = []
        self._empty_text = ""
        self._open_text = "Open"
        self._status_template = "{ready}/{total}"
        self._offline_status_text = ""
        # Team-client shared libraries use server paths that are not on this PC.
        self._libraries_remote = False
        self._shared_status_template = ""
        self._header_video = ""
        self._header_count = ""
        self._header_status = ""
        self._header_action = ""
        self._count_col_w = _COUNT_COL_MIN
        self._status_col_w = _STATUS_COL_MIN
        self._action_col_w = _ACTION_COL_MIN
        self._find_hits: list[ListFindHit] = []
        self._find_index = -1
        self._row_icon = QIcon()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        # Hosted by the library toolbar (compact); keep ownership here for find logic.
        self._find_bar = ListFindBar(self, compact=True, input_width=200)
        self._find_bar.query_changed.connect(self._on_find_query_changed)
        self._find_bar.next_requested.connect(lambda: self._step_find(1))
        self._find_bar.prev_requested.connect(lambda: self._step_find(-1))
        self._find_reveal_gen = 0

        self._column_header = QFrame()
        self._column_header.setObjectName("LibraryTreeColumnHeader")
        header_row = QHBoxLayout(self._column_header)
        # Global select-all sits above libraries — flush left, not indented to lib checkboxes.
        header_row.setContentsMargins(10, 0, 10, 0)
        header_row.setSpacing(8)

        self._select_all_cb = QCheckBox()
        self._select_all_cb.setObjectName("LibraryTreeSelectAll")
        self._select_all_cb.setTristate(True)
        self._select_all_cb.setCursor(Qt.CursorShape.PointingHandCursor)
        self._select_all_cb.stateChanged.connect(self._on_select_all_changed)

        self._header_video_label = QLabel()
        self._header_video_label.setObjectName("LibraryTreeHeaderLabel")
        self._header_video_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )

        self._header_count_label = QLabel()
        self._header_count_label.setObjectName("LibraryTreeHeaderCount")
        self._header_count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._header_status_label = QLabel()
        self._header_status_label.setObjectName("LibraryTreeHeaderStatus")
        self._header_status_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self._header_action_label = QLabel()
        self._header_action_label.setObjectName("LibraryTreeHeaderAction")
        self._header_action_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        header_row.addWidget(self._select_all_cb, 0)
        header_row.addWidget(self._header_video_label, 1)
        header_row.addWidget(self._header_count_label, 0)
        header_row.addWidget(self._header_status_label, 0)
        header_row.addWidget(self._header_action_label, 0)
        self._column_header.setVisible(False)
        self._sync_column_widths()

        self._scroll = QScrollArea()
        self._scroll.setObjectName("LibraryGroupedScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._list_host = QWidget()
        self._list_host.setObjectName("LibraryGroupedList")
        self._vbox = QVBoxLayout(self._list_host)
        self._vbox.setContentsMargins(0, 0, 0, 0)
        self._vbox.setSpacing(0)

        self._empty_state = LibraryEmptyState()
        self._empty_label = self._empty_state.hint
        self._empty_state.setVisible(False)

        self._scroll.setWidget(self._list_host)
        self._restoring_anchor = False
        self._scroll.verticalScrollBar().valueChanged.connect(self._release_collapsed_scroll_pad)
        root.addWidget(self._column_header, 0)
        root.addWidget(self._empty_state, 1)
        root.addWidget(self._scroll, 1)
        self.selection_changed.connect(self._sync_select_all_checkbox)

    @property
    def find_bar(self) -> ListFindBar:
        return self._find_bar

    def bind_empty_action(self, button: QPushButton) -> None:
        """The empty-state button runs the same add control as the toolbar."""
        self._empty_state.bind_target(button)

    def _show_empty(self, visible: bool) -> None:
        self._empty_state.setVisible(visible)
        self._empty_label.setVisible(visible)
        if visible:
            self._scroll.setVisible(False)
            self._column_header.setVisible(False)

    def set_row_icon(self, icon: QIcon) -> None:
        """Row decoration. Video libraries keep the theme video icon when this is empty."""
        self._row_icon = QIcon(icon) if icon is not None else QIcon()

    def set_action_texts(
        self,
        *,
        open_text: str = "",
        remove_text: str = "",
        empty_text: str = "",
        status_template: str = "",
        offline_status_text: str = "",
        shared_status_template: str = "",
        header_video: str = "",
        header_count: str = "",
        header_status: str = "",
        header_action: str = "",
        find_placeholder: str = "",
        find_prev: str = "",
        find_next: str = "",
        find_status: str = "",
        find_none: str = "",
        find_prev_tip: str = "",
        find_next_tip: str = "",
        empty_action: str = "",
    ) -> None:
        del remove_text  # legacy keyword kept for call-site compatibility
        if open_text:
            self._open_text = open_text
            for block in self._blocks:
                if block.open_button is not None:
                    block.open_button.setText("")
                    block.open_button.setToolTip(open_text)
                    block.open_button.setAccessibleName(open_text)
        if status_template:
            self._status_template = status_template
            for block in self._blocks:
                self._refresh_block_status_label(block)
        if offline_status_text:
            self._offline_status_text = offline_status_text
            for block in self._blocks:
                self._refresh_block_status_label(block)
        if shared_status_template:
            self._shared_status_template = shared_status_template
            for block in self._blocks:
                self._refresh_block_status_label(block)
        if any(
            (
                find_placeholder,
                find_prev,
                find_next,
                find_status,
                find_none,
                find_prev_tip,
                find_next_tip,
            )
        ):
            self._find_bar.set_texts(
                placeholder=find_placeholder,
                prev_text=find_prev,
                next_text=find_next,
                status_template=find_status,
                none_text=find_none,
                prev_tip=find_prev_tip,
                next_tip=find_next_tip,
            )
        if header_video:
            self._header_video = header_video
            self._header_video_label.setText(header_video)
        if header_count:
            self._header_count = header_count
            self._header_count_label.setText(header_count)
        if header_status:
            self._header_status = header_status
            self._header_status_label.setText(header_status)
        if header_action:
            self._header_action = header_action
            self._header_action_label.setText(header_action)
        elif open_text and not self._header_action:
            # Fallback: use the open-button label as the action column title.
            self._header_action = open_text
            self._header_action_label.setText(open_text)
        if empty_action:
            self._empty_state.set_action_text(empty_action)
        if empty_text:
            self._empty_text = empty_text
            self._empty_state.set_message(empty_text)
            if not self._blocks:
                self._show_empty(True)
        self._sync_column_widths()

    def set_libraries_remote(self, enabled: bool) -> None:
        """Mark libraries as server-shared (team client): do not treat missing local paths as offline."""
        enabled = bool(enabled)
        if self._libraries_remote == enabled:
            return
        self._libraries_remote = enabled
        for block in self._blocks:
            self._refresh_block_status_label(block)
        self._sync_column_widths()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_column_widths()
        self._fit_expanded_lists()

    def _sync_column_widths(self) -> None:
        """English 'Action' / '999/999 extracted' is wider than the Chinese headers.

        The count badge used to be sized from the header word 「数量」. A library
        of several thousand videos then drew 10000 inside that box and the border
        covered the digits.
        """
        max_videos = max((len(block.entries) for block in self._blocks), default=0)
        sample_n = max(999, max_videos)
        template = self._status_template or "{ready}/{total}"
        try:
            status_sample = template.format(ready=sample_n, total=sample_n)
        except Exception:
            status_sample = f"{sample_n}/{sample_n}"
        shared_sample = ""
        shared_tpl = self._shared_status_template or ""
        if shared_tpl:
            try:
                shared_sample = shared_tpl.format(ready=sample_n, total=sample_n)
            except Exception:
                shared_sample = shared_tpl
        count_label = next((block.count_label for block in self._blocks if block.count_label is not None), None)
        count_fm = count_label.fontMetrics() if count_label is not None else self._header_count_label.fontMetrics()
        count_sample = str(max_videos) if max_videos else "0"
        self._count_col_w = max(
            _COUNT_COL_MIN,
            self._header_count_label.fontMetrics().horizontalAdvance(self._header_count or "Count") + 16,
            count_fm.horizontalAdvance(count_sample) + _COUNT_BADGE_CHROME,
        )
        status_fm = self._header_status_label.fontMetrics()
        self._status_col_w = max(
            _STATUS_COL_MIN,
            status_fm.horizontalAdvance(self._header_status or "Status") + _STATUS_BADGE_CHROME,
            status_fm.horizontalAdvance(status_sample) + _STATUS_BADGE_CHROME,
            status_fm.horizontalAdvance(shared_sample) + _STATUS_BADGE_CHROME if shared_sample else 0,
        )
        action_fm = self._header_action_label.fontMetrics()
        self._action_col_w = max(
            _ACTION_COL_MIN,
            action_fm.horizontalAdvance(self._header_action or "Action") + 16,
            action_fm.horizontalAdvance(self._open_text or "Open") + 28,
        )
        self._header_count_label.setFixedWidth(self._count_col_w)
        self._header_status_label.setFixedWidth(self._status_col_w)
        self._header_action_label.setFixedWidth(self._action_col_w)
        for block in self._blocks:
            self._apply_block_column_widths(block)

    def _apply_block_column_widths(self, block: _LibBlock) -> None:
        if block.count_label is not None:
            block.count_label.setFixedWidth(self._count_col_w)
        if block.status_label is not None:
            block.status_label.setFixedWidth(self._status_col_w)
            self._refresh_block_status_label(block)
        if block.open_button is not None:
            block.open_button.setFixedWidth(self._action_col_w)
        if block.view is not None:
            block.view.setColumnWidth(1, max(_STATUS_COL_MIN, self._status_col_w))

    def _set_status_label_text(self, label: QLabel, text: str) -> None:
        full = str(text or "")
        label.setToolTip(full)
        width = max(1, int(self._status_col_w) - _STATUS_BADGE_CHROME)
        label.setText(
            label.fontMetrics().elidedText(full, Qt.TextElideMode.ElideRight, width)
        )

    def collect_expanded_library_paths(self) -> list[str]:
        return [os.path.normpath(b.lib_path) for b in self._blocks if b.expanded]

    def _sticky_checked_ids(self, block: _LibBlock) -> list[str]:
        if block.default_on and not block.wanted_ids:
            return [
                str(e.get("video_id") or "").strip()
                for e in block.entries
                if str(e.get("video_id") or "").strip()
            ]
        return [vid for vid in block.wanted_ids if vid]

    def _block_checked_ids(self, block: _LibBlock) -> list[str]:
        # A collapsed body is hidden. Its table must not be the source of truth:
        # hiding it can drop check state, and sync would skip that library.
        if block.expanded and block.populated and block.model is not None:
            return block.model.checked_video_ids()
        return self._sticky_checked_ids(block)

    def collect_checked_video_ids(self) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for block in self._blocks:
            for vid in self._block_checked_ids(block):
                if vid not in seen:
                    out.append(vid)
                    seen.add(vid)
        return out

    def collect_checked_library_paths(self) -> list[str]:
        """Libraries whose header checkbox is checked or partially checked."""
        out: list[str] = []
        for block in self._blocks:
            cb = block.lib_cb
            if cb is None:
                continue
            if cb.checkState() == Qt.CheckState.Unchecked:
                continue
            path = str(block.lib_path or "").strip()
            if path:
                out.append(path)
        return out

    @staticmethod
    def _entry_needs_fix(ent: dict) -> bool:
        tone = str(ent.get("status_tone") or "").strip().lower()
        if tone == "fix":
            return True
        state = str(ent.get("asset_state") or "").strip().lower()
        return state in {"missing_asset", "broken_asset"}

    @staticmethod
    def _entry_is_ready(ent: dict) -> bool:
        tone = str(ent.get("status_tone") or "").strip().lower()
        if tone == "ready":
            return True
        if tone in {"pending", "fix"}:
            return False
        if ent.get("has_transcript"):
            return True
        return str(ent.get("asset_state") or "").strip().lower() == "ready"

    def _block_is_remote_shared(self, block: _LibBlock) -> bool:
        if self._libraries_remote:
            return True
        return any(bool(ent.get("team_shared")) for ent in block.entries)

    def _refresh_block_status_label(self, block: _LibBlock) -> None:
        label = block.status_label
        if label is None:
            return
        lib_path = str(block.lib_path or "").strip()
        remote = self._block_is_remote_shared(block)
        if lib_path and not os.path.isdir(lib_path) and not remote:
            self._set_status_label_text(label, self._offline_status_text or "Path missing")
            label.setProperty("libSync", "offline")
            repolish_widget(label)
            return
        total = len(block.entries)
        ready = sum(1 for ent in block.entries if self._entry_is_ready(ent))
        needs_fix = any(self._entry_needs_fix(ent) for ent in block.entries)
        if remote:
            template = self._shared_status_template or self._status_template or "{ready}/{total}"
            try:
                self._set_status_label_text(label, template.format(ready=ready, total=total))
            except Exception:
                self._set_status_label_text(label, self._shared_status_template or "Shared library")
            label.setProperty("libSync", "shared")
            repolish_widget(label)
            return
        template = self._status_template or "{ready}/{total}"
        try:
            self._set_status_label_text(label, template.format(ready=ready, total=total))
        except Exception:
            self._set_status_label_text(label, f"{ready}/{total}")
        label.setProperty("libSync", "needs_fix" if needs_fix else "")
        repolish_widget(label)

    def collect_checked_entries(self) -> list[dict]:
        out: list[dict] = []
        for block in self._blocks:
            if block.expanded and block.populated and block.model is not None:
                out.extend(block.model.checked_entries())
                continue
            wanted = set(self._block_checked_ids(block))
            if not wanted:
                continue
            for ent in block.entries:
                vid = str(ent.get("video_id") or "").strip()
                if vid in wanted:
                    out.append(dict(ent))
        return out

    def refresh_from_entries(
        self,
        entries: Iterable[dict],
        *,
        library_paths: Iterable[str] | None = None,
        default_checked: bool = False,
        checked_video_ids: Iterable[str] | None = None,
        expanded_lib_paths: Iterable[str] | None = None,
    ) -> None:
        prev_checked = set(self.collect_checked_video_ids())
        prev_checked_libs = {
            os.path.normpath(p) for p in self.collect_checked_library_paths() if str(p).strip()
        }
        prev_expanded = set(self.collect_expanded_library_paths())
        self._clear_cards()

        by_lib: dict[str, list[dict]] = defaultdict(list)
        for ent in entries:
            if not ent.get("source_exists", True):
                continue
            lib_path = str(ent.get("library_path", "") or "").strip()
            if not lib_path:
                continue
            by_lib[lib_path].append(ent)

        all_libs: set[str] = set(by_lib.keys())
        for path in library_paths or []:
            text = str(path or "").strip()
            if text:
                all_libs.add(text)

        if not all_libs:
            self._empty_state.set_message(self._empty_text or "")
            self._show_empty(True)
            self._sync_select_all_checkbox()
            self._rebuild_find_hits(reveal=False)
            return

        self._show_empty(False)
        self._scroll.setVisible(True)
        self._column_header.setVisible(True)
        self._header_video_label.setText(self._header_video or "")
        self._header_count_label.setText(self._header_count or "")
        self._header_status_label.setText(self._header_status or "")
        self._header_action_label.setText(self._header_action or self._open_text or "")

        if expanded_lib_paths is not None:
            exp_norm = {os.path.normpath(p) for p in expanded_lib_paths if str(p).strip()}
        else:
            exp_norm = prev_expanded

        if checked_video_ids is not None:
            wanted_global = {str(v).strip() for v in checked_video_ids if str(v).strip()}
            default_on = False
            prev_checked_libs = set()
        else:
            wanted_global = prev_checked
            default_on = default_checked if not wanted_global else False

        sorted_libs = sorted(all_libs, key=lambda p: p.lower())
        for row_index, lib_path in enumerate(sorted_libs):
            vids = sorted(
                by_lib.get(lib_path, []),
                key=lambda e: str(e.get("video_rel_path") or e.get("video_path") or "").lower(),
            )
            lib_key = os.path.normpath(lib_path)
            lib_wanted = {
                str(e.get("video_id") or "").strip()
                for e in vids
                if str(e.get("video_id") or "").strip() in wanted_global
            }
            # Empty / offline shells have no video rows; keep header check across refresh.
            lib_default_on = default_on or (not vids and lib_key in prev_checked_libs)
            # Default collapsed; only restore paths the user already expanded.
            body_exp = bool(exp_norm) and lib_key in exp_norm
            block, card = self._build_library_card(
                lib_path,
                vids,
                default_on=lib_default_on,
                wanted_ids=lib_wanted,
                body_expanded=body_exp,
                row_index=row_index,
            )
            self._blocks.append(block)
            self._vbox.addWidget(card)

        self._vbox.addStretch(1)
        self._sync_column_widths()
        self.selection_changed.emit()
        self._sync_select_all_checkbox()
        self._rebuild_find_hits(reveal=False)

    def _on_find_query_changed(self, _query: str) -> None:
        self._rebuild_find_hits(reveal=True, reset_index=True)

    def _dismiss_find_highlight(self) -> None:
        """Clear find chrome after the user clicks elsewhere; query/hits stay for F3."""
        self._find_reveal_gen += 1
        clear_find_hit_highlights(self._blocks)

    def _set_focused_block(self, block: _LibBlock | None) -> None:
        for b in self._blocks:
            card = b.card
            if card is None:
                continue
            on = block is not None and b is block
            want = "true" if on else "false"
            if str(card.property("focused") or "") == want:
                continue
            card.setProperty("focused", want)
            repolish_widget(card)
            card.update()

    def _rebuild_find_hits(self, *, reveal: bool, reset_index: bool = False) -> None:
        self._find_hits = collect_grouped_find_hits(self._blocks, self._find_bar.query())
        if not self._find_hits:
            self._find_index = -1
            self._find_bar.set_match_status(0, 0)
            self._find_reveal_gen += 1
            clear_find_hit_highlights(self._blocks)
            return
        if reset_index or self._find_index < 0 or self._find_index >= len(self._find_hits):
            self._find_index = 0
        self._find_bar.set_match_status(self._find_index + 1, len(self._find_hits))
        if reveal:
            self._reveal_current_find_hit()

    def _step_find(self, delta: int) -> None:
        if not self._find_hits:
            self._rebuild_find_hits(reveal=True, reset_index=True)
            return
        self._find_index = (self._find_index + delta) % len(self._find_hits)
        self._find_bar.set_match_status(self._find_index + 1, len(self._find_hits))
        self._reveal_current_find_hit()

    def _reveal_current_find_hit(self) -> None:
        if self._find_index < 0 or self._find_index >= len(self._find_hits):
            return
        hit = self._find_hits[self._find_index]
        if hit.block_index < 0 or hit.block_index >= len(self._blocks):
            return
        block = self._blocks[hit.block_index]
        self._find_reveal_gen += 1
        gen = self._find_reveal_gen
        reveal_grouped_find_hit(
            blocks=self._blocks,
            block=block,
            entry_index=hit.entry_index,
            ensure_populated=self._ensure_populated,
            set_expanded=self._set_block_expanded,
            still_current=lambda: gen == self._find_reveal_gen,
        )
        self._set_focused_block(block)

    def patch_status_texts(self, by_video_id: dict[str, str]) -> None:
        """Cheap in-place status update without rebuilding cards."""
        if not by_video_id:
            return
        for block in self._blocks:
            for ent in block.entries:
                vid = str(ent.get("video_id") or "").strip()
                if vid in by_video_id:
                    ent["status_text"] = by_video_id[vid]
            if block.populated and block.model is not None:
                block.model.update_status_texts(by_video_id)
            self._refresh_block_status_label(block)

    def _release_collapsed_scroll_pad(self, value: int) -> None:
        release_collapsed_scroll_pad(
            self._list_host,
            value,
            restoring=bool(getattr(self, "_restoring_anchor", False)),
        )

    def _clear_cards(self) -> None:
        self._blocks.clear()
        if self._list_host.minimumHeight() > 0:
            self._list_host.setMinimumHeight(0)
        while self._vbox.count():
            item = self._vbox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _row_file_icon(self, view: QWidget) -> QIcon:
        if not self._row_icon.isNull():
            return self._row_icon
        return self._video_icon(view)

    @staticmethod
    def _video_icon(view: QWidget) -> QIcon:
        st = view.style()
        generic = st.standardIcon(QStyle.StandardPixmap.SP_FileIcon)
        return QIcon.fromTheme("video-x-generic", QIcon.fromTheme("video-mp4", generic))

    def _build_library_card(
        self,
        lib_path: str,
        vids: list[dict],
        *,
        default_on: bool,
        wanted_ids: set[str],
        body_expanded: bool,
        row_index: int = 0,
    ) -> tuple[_LibBlock, QFrame]:
        block = _LibBlock()
        block.lib_path = lib_path
        block.entries = vids
        block.default_on = default_on
        block.wanted_ids = set(wanted_ids)
        block.expanded = bool(body_expanded)

        card = QFrame()
        card.setObjectName("LibraryLibCard")
        card.setProperty("rowStripe", "odd" if row_index % 2 else "even")
        block.card = card
        outer = QVBoxLayout(card)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QFrame()
        header.setObjectName("LibraryLibHeader")
        top = QHBoxLayout(header)
        top.setContentsMargins(10, 0, 10, 0)
        top.setSpacing(8)

        collapse = QToolButton()
        collapse.setObjectName("LibraryLibCollapseBtn")
        collapse.setAutoRaise(True)
        collapse.setCursor(Qt.CursorShape.PointingHandCursor)
        collapse.setArrowType(Qt.ArrowType.DownArrow if body_expanded else Qt.ArrowType.RightArrow)
        collapse.setFixedSize(24, 24)
        block.collapse = collapse

        lib_cb = QCheckBox()
        lib_cb.setObjectName("LibraryLibCheck")
        # Empty offline shells need a plain on/off check so Remove stays usable;
        # libraries with videos keep tristate for partial selection.
        lib_cb.setTristate(bool(vids))
        lib_cb.setCursor(Qt.CursorShape.PointingHandCursor)
        block.lib_cb = lib_cb

        title = _ClickLabel(os.path.basename(os.path.normpath(lib_path)) or lib_path)
        title.setObjectName("LibraryLibTitle")
        title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        title.setToolTip(lib_path)
        title.setCursor(Qt.CursorShape.PointingHandCursor)
        lib_cb.setAccessibleName(title.text())

        count_label = QLabel(str(len(vids)))
        count_label.setObjectName("LibraryLibCount")
        count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        count_label.setMinimumWidth(28)
        block.count_label = count_label

        btn_open = LibraryIconButton("folder")
        btn_open.setObjectName("LibraryLibAction")
        btn_open.setToolTip(self._open_text)
        btn_open.setAccessibleName(self._open_text)
        btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open.clicked.connect(lambda _=False, p=lib_path: self.open_library_requested.emit(p))
        block.open_button = btn_open

        status_label = QLabel()
        status_label.setObjectName("LibraryLibSyncStatus")
        status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        block.status_label = status_label
        self._refresh_block_status_label(block)

        body = QWidget()
        body.setObjectName("LibraryLibBody")
        block.body = body
        body_l = QVBoxLayout(body)
        # Nest under header title: past collapse(24)+gap+checkbox, not just the arrow.
        body_l.setContentsMargins(56, 0, 12, 4)
        body_l.setSpacing(0)

        model = LibraryVideoTableModel(body)
        model.set_video_icon(self._row_file_icon(body))
        block.model = model

        view = _LibraryVideoView(body)
        view.setObjectName("LibraryGroupedLibTree")
        view.setModel(model)
        view.setShowGrid(False)
        view.setFrameShape(QFrame.Shape.NoFrame)
        view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        view.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        view.setAlternatingRowColors(True)
        view.setWordWrap(False)
        view.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        view.setAutoScroll(False)
        view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        view.verticalHeader().setVisible(False)
        view.horizontalHeader().setVisible(False)
        # Fixed sections: ResizeToContents measures every row and relayouts while scrolling,
        # which stutters a thousand-row library and snaps the scrollbar back to the top.
        view.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        view.verticalHeader().setDefaultSectionSize(_ROW_HEIGHT)
        view.setIconSize(QSize(16, 16))
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.setFixedHeight(0)
        hh = view.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        view.setColumnWidth(1, max(_STATUS_COL_MIN, self._status_col_w))
        block.view = view
        body_l.addWidget(view)

        model.dataChanged.connect(lambda *_args, b=block: self._sync_lib_checkbox_from_videos(b, force=True))

        collapse.clicked.connect(lambda: self._on_user_toggle_expand(block))
        title.clicked.connect(lambda: self._on_user_toggle_expand(block))

        top.addWidget(collapse, 0)
        top.addWidget(lib_cb, 0)
        top.addWidget(title, 1)
        top.addWidget(count_label, 0)
        top.addWidget(status_label, 0)
        top.addWidget(btn_open, 0)
        self._apply_block_column_widths(block)
        outer.addWidget(header)
        outer.addWidget(body)
        body.setVisible(block.expanded)
        card.setProperty("expanded", "true" if block.expanded else "false")

        lib_cb.stateChanged.connect(lambda st, blk=block: self._on_library_state_changed(blk, st))
        view.pressed.connect(lambda *_args, b=block: self._on_video_row_pressed(b))

        if block.expanded:
            self._ensure_populated(block)
            self._fit_expanded_list(block)
        else:
            # Reflect sticky checks on header without loading rows.
            self._sync_lib_checkbox_from_sticky(block)

        return block, card

    def _on_video_row_pressed(self, block: _LibBlock) -> None:
        self._dismiss_find_highlight()
        self._set_focused_block(block)

    def _on_user_toggle_expand(self, block: _LibBlock) -> None:
        self._dismiss_find_highlight()
        self._set_focused_block(block)
        self._set_block_expanded(block, not block.expanded)

    def _remember_checks(self, block: _LibBlock) -> None:
        if not block.populated or block.model is None:
            return
        block.wanted_ids = set(block.model.checked_video_ids())
        _n, total = block.model.check_stats()
        block.default_on = bool(total) and len(block.wanted_ids) >= total

    def _apply_sticky_checks(self, block: _LibBlock) -> None:
        if not block.populated or block.model is None:
            return
        sticky = set(self._sticky_checked_ids(block))
        if set(block.model.checked_video_ids()) == sticky:
            return
        block.model.set_checked_ids(sticky)

    def _set_block_expanded(self, block: _LibBlock, on: bool) -> None:
        on = bool(on)
        anchor_y = viewport_anchor_y(self._scroll, block.card)
        self._restoring_anchor = True
        try:
            if block.expanded and not on:
                self._remember_checks(block)
            block.expanded = on
            if block.body is not None:
                block.body.setVisible(block.expanded)
            card = block.card
            if card is not None:
                card.setProperty("expanded", "true" if block.expanded else "false")
                repolish_widget(card)
            if block.collapse is not None:
                block.collapse.setArrowType(
                    Qt.ArrowType.DownArrow if block.expanded else Qt.ArrowType.RightArrow
                )
            if block.expanded:
                self._ensure_populated(block)
                self._apply_sticky_checks(block)
                self._fit_expanded_list(block)
            restore_viewport_anchor(self._scroll, block.card, anchor_y)
        finally:
            self._restoring_anchor = False

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().resizeEvent(event)
        # Maximizing the window resizes every page, including this one while it
        # is hidden. Fitting a thousand-row list on each of those events is what
        # makes the fullscreen toggle feel stuck.
        if not self.isVisible():
            return
        timer = getattr(self, "_fit_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(40)
            timer.timeout.connect(self._fit_expanded_lists)
            self._fit_timer = timer
        timer.start()

    def _fit_expanded_lists(self) -> None:
        outer = self._scroll.verticalScrollBar() if self._scroll is not None else None
        keep_outer = outer.value() if outer is not None else 0
        for block in self._blocks:
            if block.expanded:
                self._fit_expanded_list(block)
        if outer is not None and outer.value() != keep_outer:
            outer.setValue(min(keep_outer, outer.maximum()))

    def _fit_expanded_list(self, block: _LibBlock) -> None:
        view = block.view
        if view is None:
            return
        model = view.model()
        rows = model.rowCount() if model is not None else 0
        if rows <= 0:
            content = 0
        else:
            header = view.verticalHeader()
            section = max(1, header.defaultSectionSize())
            # Uniform rows: do not ask the header to walk every section while scrolling.
            content = rows * section
            content += view.frameWidth() * 2
        header_widget = block.collapse.parentWidget() if block.collapse is not None else None
        header_height = header_widget.sizeHint().height() if header_widget is not None else 0
        body_margin = 0
        if block.body is not None and block.body.layout() is not None:
            body_margin = block.body.layout().contentsMargins().bottom()
        viewport = self._scroll.viewport().height() if self._scroll is not None else 0
        height = expanded_library_list_height(
            content_height=content,
            viewport_height=viewport,
            header_height=header_height,
            body_margin=body_margin,
        )
        bar = view.verticalScrollBar()
        keep = bar.value() if bar is not None else 0
        if view.height() != height:
            view.setFixedHeight(height)
        if bar is not None and bar.value() != keep:
            bar.setValue(min(keep, bar.maximum()))

    def _ensure_populated(self, block: _LibBlock) -> None:
        if block.populated or block.model is None:
            return
        block.model.set_rows(
            block.entries,
            checked_ids=block.wanted_ids or None,
            default_on=block.default_on and not block.wanted_ids,
            preserve_checked=False,
        )
        block.populated = True
        self._sync_lib_checkbox_from_videos(block, force=True)

    def _on_library_state_changed(self, block: _LibBlock, state: int) -> None:
        if self._silent:
            return
        self._dismiss_find_highlight()
        self._set_focused_block(block)
        cs = Qt.CheckState(state)
        checked = cs != Qt.CheckState.Unchecked
        if cs == Qt.CheckState.PartiallyChecked:
            checked = True
            self._silent = True
            try:
                block.lib_cb.blockSignals(True)
                block.lib_cb.setCheckState(Qt.CheckState.Checked)
                block.lib_cb.blockSignals(False)
            finally:
                self._silent = False

        # Offline / empty shells have no video rows. Selection is stored on
        # default_on — if we only toggle the model, _sync_* snaps back to unchecked.
        if not block.entries:
            block.default_on = checked
            block.wanted_ids.clear()
            if block.populated and block.model is not None:
                block.model.set_all_checked(False)
            self._sync_lib_checkbox_from_sticky(block)
            self.selection_changed.emit()
            return

        if not block.populated:
            # Selecting a large collapsed library: mark all ids without building widgets.
            if checked:
                block.wanted_ids = {
                    str(e.get("video_id") or "").strip()
                    for e in block.entries
                    if str(e.get("video_id") or "").strip()
                }
                block.default_on = True
            else:
                block.wanted_ids.clear()
                block.default_on = False
            self._sync_lib_checkbox_from_sticky(block)
            self.selection_changed.emit()
            return

        if block.model is not None:
            block.model.set_all_checked(checked)
            block.wanted_ids = set(block.model.checked_video_ids())
            block.default_on = checked and not block.wanted_ids
        self._sync_lib_checkbox_from_videos(block, force=True)
        self.selection_changed.emit()

    def _sync_lib_checkbox_from_sticky(self, block: _LibBlock) -> None:
        tot = sum(1 for e in block.entries if str(e.get("video_id") or "").strip())
        # Empty / offline shells have no video rows, but users still need to check them
        # to click Remove Library after deleting folders from disk.
        if tot == 0:
            self._silent = True
            try:
                block.lib_cb.blockSignals(True)
                block.lib_cb.setCheckState(
                    Qt.CheckState.Checked if block.default_on else Qt.CheckState.Unchecked
                )
                block.lib_cb.blockSignals(False)
            finally:
                self._silent = False
            return
        n = len(block.wanted_ids) if not block.default_on else (tot if block.wanted_ids or block.default_on else 0)
        if block.default_on and not block.wanted_ids:
            n = tot
        elif block.wanted_ids:
            n = len(block.wanted_ids)
        else:
            n = 0
        self._silent = True
        try:
            block.lib_cb.blockSignals(True)
            if n == 0:
                block.lib_cb.setCheckState(Qt.CheckState.Unchecked)
            elif n >= tot:
                block.lib_cb.setCheckState(Qt.CheckState.Checked)
            else:
                block.lib_cb.setCheckState(Qt.CheckState.PartiallyChecked)
            block.lib_cb.blockSignals(False)
        finally:
            self._silent = False

    def _sync_lib_checkbox_from_videos(self, block: _LibBlock, *, force: bool = False) -> None:
        if self._silent and not force:
            return
        if block.model is None:
            return
        n, tot = block.model.check_stats()
        block.wanted_ids = set(block.model.checked_video_ids())
        self._silent = True
        try:
            block.lib_cb.blockSignals(True)
            if tot == 0:
                block.lib_cb.setCheckState(
                    Qt.CheckState.Checked if block.default_on else Qt.CheckState.Unchecked
                )
            elif n == 0:
                block.lib_cb.setCheckState(Qt.CheckState.Unchecked)
            elif n == tot:
                block.lib_cb.setCheckState(Qt.CheckState.Checked)
            else:
                block.lib_cb.setCheckState(Qt.CheckState.PartiallyChecked)
            block.lib_cb.blockSignals(False)
        finally:
            self._silent = False
        self.selection_changed.emit()

    def _on_select_all_changed(self, state: int) -> None:
        if self._silent:
            return
        self._dismiss_find_highlight()
        cs = Qt.CheckState(state)
        if cs == Qt.CheckState.PartiallyChecked:
            # Treat partial click as "select all".
            self._silent = True
            try:
                self._select_all_cb.blockSignals(True)
                self._select_all_cb.setCheckState(Qt.CheckState.Checked)
                self._select_all_cb.blockSignals(False)
            finally:
                self._silent = False
            cs = Qt.CheckState.Checked
        checked = cs == Qt.CheckState.Checked
        self._silent = True
        try:
            for block in self._blocks:
                if block.lib_cb is None:
                    continue
                block.lib_cb.blockSignals(True)
                block.lib_cb.setCheckState(
                    Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
                )
                block.lib_cb.blockSignals(False)
                if not block.entries:
                    block.default_on = checked
                    block.wanted_ids.clear()
                    if block.populated and block.model is not None:
                        block.model.set_all_checked(False)
                elif not block.populated:
                    if checked:
                        block.wanted_ids = {
                            str(e.get("video_id") or "").strip()
                            for e in block.entries
                            if str(e.get("video_id") or "").strip()
                        }
                        block.default_on = True
                    else:
                        block.wanted_ids.clear()
                        block.default_on = False
                elif block.model is not None:
                    block.model.set_all_checked(checked)
                    block.wanted_ids = set(block.model.checked_video_ids())
                    block.default_on = checked and not block.wanted_ids
        finally:
            self._silent = False
        self.selection_changed.emit()

    def _sync_select_all_checkbox(self) -> None:
        cb = getattr(self, "_select_all_cb", None)
        if cb is None:
            return
        total_libs = 0
        checked_libs = 0
        partial = False
        for block in self._blocks:
            if block.lib_cb is None:
                continue
            total_libs += 1
            st = block.lib_cb.checkState()
            if st == Qt.CheckState.Checked:
                checked_libs += 1
            elif st == Qt.CheckState.PartiallyChecked:
                partial = True
        self._silent = True
        try:
            cb.blockSignals(True)
            if total_libs == 0 or checked_libs == 0 and not partial:
                cb.setCheckState(Qt.CheckState.Unchecked)
            elif checked_libs >= total_libs and not partial:
                cb.setCheckState(Qt.CheckState.Checked)
            else:
                cb.setCheckState(Qt.CheckState.PartiallyChecked)
            cb.blockSignals(False)
        finally:
            self._silent = False
