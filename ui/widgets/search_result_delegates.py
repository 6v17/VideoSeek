"""Delegates for virtualized search-result QTableView.

- Thumb: paints fitted pixmap (no QLabel per row)
- Video: paints optional rich-text HTML for dialogue/tag hits
- Actions: createEditor builds real QPushButtons only when the view opens a
  persistent editor for a visible row (off-screen rows stay widget-free)
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QTextDocument
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem, QWidget

from ui.views.table_views import _build_result_actions
from ui.widgets.search_result_table_model import (
    GroupMetaRole,
    ScoreValueRole,
    ThumbRole,
    VideoHtmlRole,
)
from ui.widgets.thumb_cell import fit_thumb_pixmap


def _theme_colors() -> dict:
    try:
        from PySide6.QtWidgets import QApplication

        from ui.widgets.styles import THEME_COLORS_DARK, THEME_COLORS_LIGHT

        app = QApplication.instance()
        if app is not None:
            bg = app.palette().color(app.palette().ColorRole.Window)
            return THEME_COLORS_DARK if bg.lightness() < 128 else THEME_COLORS_LIGHT
    except Exception:
        pass
    return {"FIELD": "#242424", "LINE": "#454545", "MUTED": "#a3a3a3", "TEXT": "#e5e5e5", "ACCENT": "#0078d4"}


def _accent_color() -> QColor:
    return QColor(str(_theme_colors().get("ACCENT") or "#0078d4"))


def _row_hover_color() -> QColor:
    return QColor(str(_theme_colors().get("BUTTON_SOFT_HOVER") or "#3a3a3a"))


def mark_row_hover(option, index) -> None:
    """QSS :hover is per cell. Mark every cell in the row under the pointer."""
    view = option.widget
    if view is None:
        return
    if int(getattr(view, "hover_row", -1)) != int(index.row()):
        return
    if option.state & QStyle.StateFlag.State_Selected:
        return
    option.state |= QStyle.StateFlag.State_MouseOver


def paint_action_disclosure(painter: QPainter, rect: QRect, *, expanded: bool) -> None:
    """Always-visible chevron. It is paint, not a child widget, so the column keeps receiving hover."""
    colors = _theme_colors()
    side = 22
    box = QRect(0, 0, side, side)
    box.moveCenter(rect.center())
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    fill = QColor(str(colors.get("ACCENT_SOFT") if expanded else colors.get("BUTTON_SOFT") or "#3e3e3e"))
    ring = QColor(str(colors.get("ACCENT") if expanded else colors.get("LINE_STRONG") or colors.get("LINE") or "#454545"))
    painter.setPen(ring)
    painter.setBrush(fill)
    painter.drawEllipse(box)
    mark = QColor(str(colors.get("ACCENT") if expanded else colors.get("TEXT") or "#e5e5e5"))
    painter.setPen(QPen(mark, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    center_x = box.center().x()
    center_y = box.center().y()
    if expanded:
        painter.drawLine(center_x - 4, center_y - 2, center_x, center_y + 3)
        painter.drawLine(center_x, center_y + 3, center_x + 4, center_y - 2)
    else:
        painter.drawLine(center_x + 3, center_y - 4, center_x - 2, center_y)
        painter.drawLine(center_x - 2, center_y, center_x + 3, center_y + 4)
    painter.restore()


def paint_row_hover(painter: QPainter, option, index) -> None:
    if option.state & QStyle.StateFlag.State_Selected:
        return
    view = option.widget
    if view is None or int(getattr(view, "hover_row", -1)) != int(index.row()):
        return
    painter.fillRect(option.rect, _row_hover_color())


def _member_wash() -> QColor:
    color = QColor(_accent_color())
    color.setAlpha(46)
    return color


def paint_member_wash(painter: QPainter, rect: QRect, *, selected: bool, palette) -> None:
    """Tint an expanded duplicate row so it is not another ordinary hit."""
    if selected:
        painter.fillRect(rect, palette.highlight())
        return
    painter.fillRect(rect, _member_wash())
    painter.fillRect(QRect(rect.left(), rect.top(), 3, rect.height()), _accent_color())


def group_badge_chip_rect(cell: QRect, badge: str, metrics) -> QRect:
    """Count chip on the thumbnail's top-right, inside the preview frame."""
    label = str(badge or "")
    text_w = metrics.horizontalAdvance(label)
    margin = 6
    inset = 4
    box = cell.adjusted(margin, margin, -margin, -margin)
    chip_h = 20
    chip_w = max(chip_h, text_w + 12)
    chip_w = min(chip_w, max(chip_h, box.width() - inset * 2))
    x = box.right() - inset - chip_w + 1
    y = box.top() + inset
    return QRect(x, y, max(1, chip_w), max(1, chip_h))


def paint_group_badge(painter: QPainter, chip: QRect, badge: str, metrics) -> None:
    """Accent count pill. Drawn over the thumbnail so the filename keeps the full cell."""
    colors = _theme_colors()
    accent = QColor(str(colors.get("ACCENT") or "#0078d4"))
    fill = QColor(str(colors.get("ACCENT_SOFT") or "#e8f3fc"))
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(QPen(accent, 1))
    painter.setBrush(fill)
    painter.drawRoundedRect(chip, 4, 4)
    painter.setPen(accent)
    painter.drawText(
        chip,
        int(Qt.AlignmentFlag.AlignCenter),
        metrics.elidedText(badge, Qt.TextElideMode.ElideRight, max(1, chip.width() - 8)),
    )
    painter.restore()


class SearchResultPlainDelegate(QStyledItemDelegate):
    """Default cells. Expanded group members get a wash instead of a plain row."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:  # noqa: N802
        meta = index.data(GroupMetaRole) or {}
        if not isinstance(meta, dict) or not meta.get("member"):
            mark_row_hover(option, index)
            super().paint(painter, option, index)
            return
        self.initStyleOption(option, index)
        painter.save()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        paint_member_wash(painter, option.rect, selected=selected, palette=option.palette)
        painter.setPen(option.palette.highlightedText().color() if selected else option.palette.text().color())
        painter.setFont(option.font)
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        painter.drawText(
            option.rect.adjusted(10, 0, -8, 0),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            option.fontMetrics.elidedText(text, Qt.TextElideMode.ElideRight, max(1, option.rect.width() - 18)),
        )
        painter.restore()


class SearchResultThumbDelegate(QStyledItemDelegate):
    """Paint preview frames; breathing placeholder when no pixmap yet."""

    group_toggle_requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        # Loading placeholder breathes between FIELD and TRACK, same as the grid.
        self._shimmer_phase_b = False

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:  # noqa: N802
        self.initStyleOption(option, index)
        mark_row_hover(option, index)
        painter.save()
        meta = index.data(GroupMetaRole) or {}
        member = isinstance(meta, dict) and bool(meta.get("member"))
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if member:
            paint_member_wash(painter, option.rect, selected=selected, palette=option.palette)
        elif selected:
            painter.fillRect(option.rect, option.palette.highlight())
        else:
            paint_row_hover(painter, option, index)
        colors = _theme_colors()
        margin = 6
        box = option.rect.adjusted(margin, margin, -margin, -margin)
        thumb = index.data(ThumbRole)
        has_thumb = isinstance(thumb, QPixmap) and not thumb.isNull()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QColor(str(colors.get("LINE") or "#454545")))
        base_key = "FIELD" if has_thumb or not self._shimmer_phase_b else "TRACK"
        painter.setBrush(QColor(str(colors.get(base_key) or colors.get("FIELD") or "#242424")))
        painter.drawRoundedRect(box, 6, 6)

        if has_thumb:
            fitted = fit_thumb_pixmap(thumb, max(1, box.width() - 4), max(1, box.height() - 4))
            x = box.x() + (box.width() - fitted.width() // max(1, int(fitted.devicePixelRatio() or 1))) // 2
            y = box.y() + (box.height() - fitted.height() // max(1, int(fitted.devicePixelRatio() or 1))) // 2
            # devicePixelRatio-aware target size in logical pixels
            dpr = float(fitted.devicePixelRatio() or 1.0)
            logical_w = int(round(fitted.width() / dpr))
            logical_h = int(round(fitted.height() / dpr))
            x = box.x() + max(0, (box.width() - logical_w) // 2)
            y = box.y() + max(0, (box.height() - logical_h) // 2)
            painter.drawPixmap(x, y, logical_w, logical_h, fitted)
        else:
            text = str(index.data(Qt.ItemDataRole.DisplayRole) or "—")
            painter.setPen(QColor(str(colors.get("MUTED") or "#a3a3a3")))
            painter.drawText(box, int(Qt.AlignmentFlag.AlignCenter), text)
        if isinstance(meta, dict) and meta.get("show_badge") and meta.get("badge"):
            badge = str(meta.get("badge") or "")
            chip = group_badge_chip_rect(option.rect, badge, option.fontMetrics)
            paint_group_badge(painter, chip, badge, option.fontMetrics)
        painter.restore()

    def editorEvent(self, event, model, option, index) -> bool:  # noqa: N802
        del model
        meta = index.data(GroupMetaRole) or {}
        if not isinstance(meta, dict) or not meta.get("show_badge"):
            return False
        if event.type() not in {QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick}:
            return False
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        chip = group_badge_chip_rect(option.rect, str(meta.get("badge") or ""), option.fontMetrics)
        if not chip.contains(pos):
            return False
        if event.type() == QEvent.Type.MouseButtonRelease:
            self.group_toggle_requested.emit(int(meta.get("group_id", -1)))
        return True

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # noqa: N802
        del index
        return QSize(max(120, option.rect.width()), max(56, option.rect.height()))


class SearchResultVideoDelegate(QStyledItemDelegate):
    """Plain text by default; rich HTML for dialogue/tag highlight rows."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:  # noqa: N802
        meta = index.data(GroupMetaRole) or {}
        mark_row_hover(option, index)
        if isinstance(meta, dict) and meta.get("member"):
            self._paint_member_name(painter, option, index)
            return
        html = index.data(VideoHtmlRole)
        if not html:
            self._paint_plain_name(painter, option, index)
            return
        self.initStyleOption(option, index)
        mark_row_hover(option, index)
        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight())
        else:
            paint_row_hover(painter, option, index)
        doc = QTextDocument()
        colors = _theme_colors()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        body = str(colors.get("HEADLINE") if selected else colors.get("TEXT") or "#e5e5e5")
        hit = str(colors.get("ACCENT") or "#60a5fa")
        doc.setDefaultStyleSheet(f"div {{ color: {body}; }} .hit {{ color: {hit}; font-weight: 700; }}")
        doc.setHtml(str(html))
        doc.setTextWidth(max(1, option.rect.width() - 8))
        painter.translate(option.rect.x() + 4, option.rect.y() + max(0, (option.rect.height() - doc.size().height()) / 2))
        doc.drawContents(painter)
        painter.restore()

    def _paint_member_name(self, painter: QPainter, option, index) -> None:
        self.initStyleOption(option, index)
        painter.save()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        paint_member_wash(painter, option.rect, selected=selected, palette=option.palette)
        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        painter.setPen(option.palette.highlightedText().color() if selected else option.palette.text().color())
        painter.drawText(
            option.rect.adjusted(12, 0, -8, 0),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            option.fontMetrics.elidedText(name, Qt.TextElideMode.ElideMiddle, max(1, option.rect.width() - 20)),
        )
        painter.restore()

    def _paint_plain_name(self, painter: QPainter, option, index) -> None:
        """Frame/tag rows show just the filename: left-aligned, middle-elided."""
        self.initStyleOption(option, index)
        painter.save()
        meta = index.data(GroupMetaRole) or {}
        member = isinstance(meta, dict) and bool(meta.get("member"))
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if member:
            paint_member_wash(painter, option.rect, selected=selected, palette=option.palette)
        elif selected:
            painter.fillRect(option.rect, option.palette.highlight())
        else:
            paint_row_hover(painter, option, index)
        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        painter.setPen(option.palette.highlightedText().color() if selected else option.palette.text().color())
        painter.setFont(option.font)
        painter.drawText(
            option.rect.adjusted(10, 0, -8, 0),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine),
            option.fontMetrics.elidedText(name, Qt.TextElideMode.ElideMiddle, max(1, option.rect.width() - 18)),
        )
        painter.restore()


class SearchResultScoreDelegate(QStyledItemDelegate):
    """Similarity percent + a thin track/bar under it so magnitude reads at a glance."""

    _BAR_HEIGHT = 4
    _BAR_GAP = 6
    _BAR_MAX_WIDTH = 72

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:  # noqa: N802
        self.initStyleOption(option, index)
        mark_row_hover(option, index)
        painter.save()
        meta = index.data(GroupMetaRole) or {}
        member = isinstance(meta, dict) and bool(meta.get("member"))
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if member:
            paint_member_wash(painter, option.rect, selected=selected, palette=option.palette)
        elif selected:
            painter.fillRect(option.rect, option.palette.highlight())
        else:
            paint_row_hover(painter, option, index)

        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        painter.setPen(option.palette.highlightedText().color() if selected else option.palette.text().color())
        painter.setFont(option.font)
        text_rect = option.rect.adjusted(4, 2, -4, -(self._BAR_HEIGHT + self._BAR_GAP + 2))
        painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignCenter), text)

        frac = self._score_fraction(index, text)
        colors = _theme_colors()
        track_w = min(self._BAR_MAX_WIDTH, max(24, option.rect.width() - 28))
        bar = QRect(0, 0, track_w, self._BAR_HEIGHT)
        bar.moveCenter(option.rect.center())
        bar.moveTop(option.rect.center().y() + option.fontMetrics.height() // 2 + self._BAR_GAP)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(str(colors.get("BUTTON_SOFT") or colors.get("LINE") or "#3e3e3e")))
        painter.drawRoundedRect(bar, 2, 2)
        fill_w = max(self._BAR_HEIGHT if frac > 0 else 0, int(round(track_w * frac)))
        if fill_w > 0:
            fill = QColor(str(colors.get("ACCENT") or "#0078d4"))
            fill.setAlpha(255 if frac >= 0.9 else 140 if frac >= 0.7 else 75)
            painter.setBrush(fill)
            painter.drawRoundedRect(QRect(bar.left(), bar.top(), min(fill_w, track_w), bar.height()), 2, 2)
        painter.restore()

    @staticmethod
    def _score_fraction(index, text: str) -> float:
        value = index.data(ScoreValueRole)
        try:
            frac = float(value)
        except (TypeError, ValueError):
            digits = "".join(ch for ch in str(text) if ch.isdigit() or ch == ".")
            try:
                frac = float(digits) / 100.0
            except ValueError:
                return 0.0
        return max(0.0, min(1.0, frac))


class SearchResultActionsDelegate(QStyledItemDelegate):
    """Paint empty action cells; ResultTable attaches buttons via setIndexWidget for visible rows.

    createEditor remains available as a fallback, but the live path uses setIndexWidget
    so offscreen Qt platforms still parent buttons under the viewport.
    """

    def createEditor(self, parent, option, index):  # noqa: N802
        del option
        model = index.model()
        ent = index.data(Qt.ItemDataRole.UserRole) or {}
        if not isinstance(ent, dict):
            ent = {}
        handlers = {}
        texts = {}
        if model is not None and hasattr(model, "action_handlers"):
            handlers = model.action_handlers()
            texts = dict(getattr(model, "texts", {}) or {})
        on_preview = handlers.get("on_preview") or (lambda *_a, **_k: None)
        on_locate = handlers.get("on_locate") or (lambda *_a, **_k: None)
        on_export = handlers.get("on_export") or (lambda *_a, **_k: None)
        editor = _build_result_actions(
            ent.get("video_path") or "",
            float(ent.get("start_sec") or 0.0),
            float(ent.get("end_sec") or 0.0),
            on_preview,
            on_locate,
            on_export,
            texts,
            match_kind=str(ent.get("match_kind") or "frame"),
            on_deep_locate=handlers.get("on_deep_locate"),
            on_add_to_shot_list=handlers.get("on_add_to_shot_list"),
            anchor_score=float(ent.get("score") or 0.0),
            preview_sec=ent.get("preview_sec"),
        )
        return editor if editor is not None else QWidget(parent)

    def updateEditorGeometry(self, editor, option, index) -> None:  # noqa: N802
        del index
        editor.setGeometry(option.rect)

    def setEditorData(self, editor, index) -> None:  # noqa: N802
        del editor, index

    def setModelData(self, editor, model, index) -> None:  # noqa: N802
        del editor, model, index

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:  # noqa: N802
        self.initStyleOption(option, index)
        mark_row_hover(option, index)
        meta = index.data(GroupMetaRole) or {}
        if isinstance(meta, dict) and meta.get("member"):
            selected = bool(option.state & QStyle.StateFlag.State_Selected)
            paint_member_wash(painter, option.rect, selected=selected, palette=option.palette)
        elif option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight())
        else:
            paint_row_hover(painter, option, index)
        view = option.widget
        bar = getattr(view, "_hover_bar", None) if view is not None else None
        expanded = (
            view is not None
            and int(getattr(view, "hover_row", -1)) == int(index.row())
            and bar is not None
            and bar.isVisible()
        )
        paint_action_disclosure(painter, option.rect, expanded=expanded)
