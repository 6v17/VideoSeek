"""Keep rounded chrome from showing the square edge underneath.

Qt ignores a radius that is larger than the widget, and Windows still clips
tooltips and frameless popups to a rectangle. The square edge then sits
outside the curve as a leftover line.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette, QRegion
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QProxyStyle,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleFactory,
    QStyleHintReturnMask,
    QStyleOptionViewItem,
    QToolButton,
    QWidget,
)

# Match RADIUS_MD / RADIUS_LG in ui.widgets.styles.
_TOOLTIP_RADIUS = 8
_POPUP_RADIUS = {
    "SettingDetailPopup": 8,
    "TagSuggestPopup": 8,
    "ComposeImagePopup": 8,
    "ImageQueryPreview": 8,
}


def rounded_region(rect: QRect, radius: int) -> QRegion:
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), float(radius), float(radius))
    return QRegion(path.toFillPolygon().toPolygon())


def _base_style_key() -> str:
    current = QApplication.style()
    name = str(current.objectName() or "").strip()
    keys = list(QStyleFactory.keys())
    if name in keys:
        return name
    class_name = current.metaObject().className().lower()
    for key in keys:
        if key.lower() in class_name:
            return key
    return keys[0] if keys else "Fusion"


class _ComboPopupDelegate(QStyledItemDelegate):
    """Menu rows for every combo. The Windows style otherwise paints a solid accent bar."""

    def paint(self, painter, option, index):  # noqa: N802
        colors = _combo_colors()
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = opt.rect.adjusted(2, 2, -2, -2)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        if selected or hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors["ACCENT_SOFT"] if selected else colors["BUTTON_SOFT_HOVER"]))
            painter.drawRect(rect)
        painter.setFont(opt.font)
        painter.setPen(QColor(colors["HEADLINE"]))
        text = opt.text or str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        text_rect = rect.adjusted(8, 0, -4, 0)
        shown = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(0, text_rect.width()))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, shown)
        painter.restore()

    def sizeHint(self, option, index):  # noqa: N802
        hint = super().sizeHint(option, index)
        return QSize(hint.width(), max(int(hint.height()), 32))


def _combo_colors() -> dict:
    from ui.widgets.styles import theme_color_map

    app = QApplication.instance()
    dark = True
    if app is not None and app.property("videoseek_is_dark") is not None:
        dark = bool(app.property("videoseek_is_dark"))
    return theme_color_map(dark)


class RoundedFrameStyle(QProxyStyle):
    """Clip tooltips to the rounded border, and drop the native square button frame."""

    def __init__(self, key: str):
        super().__init__(key)

    def styleHint(self, hint, option=None, widget=None, returnData=None):  # noqa: N802
        if hint == QStyle.StyleHint.SH_ToolTip_Mask and isinstance(returnData, QStyleHintReturnMask):
            rect = option.rect if option is not None else QRect()
            if rect.width() >= _TOOLTIP_RADIUS * 2 and rect.height() >= _TOOLTIP_RADIUS * 2:
                returnData.region = rounded_region(rect, _TOOLTIP_RADIUS)
                return 1
        return super().styleHint(hint, option, widget, returnData)

    def polish(self, widget):  # noqa: N802
        super().polish(widget)
        if isinstance(widget, QPushButton):
            if not widget.isFlat():
                widget.setFlat(True)
        elif isinstance(widget, QToolButton):
            if not widget.autoRaise():
                widget.setAutoRaise(True)
        elif isinstance(widget, QComboBox):
            # A hard mask turns the curve into a black stair. Leave the antialiased radius.
            if not widget.mask().isEmpty():
                widget.clearMask()
            colors = _combo_colors()
            palette = widget.palette()
            ink = QColor(colors["HEADLINE"])
            palette.setColor(QPalette.ColorRole.Text, ink)
            palette.setColor(QPalette.ColorRole.WindowText, ink)
            palette.setColor(QPalette.ColorRole.ButtonText, ink)
            widget.setPalette(palette)
            view = widget.view()
            if view is not None and not isinstance(view.itemDelegate(), _ComboPopupDelegate):
                view.setItemDelegate(_ComboPopupDelegate(view))
            if view is not None:
                view.setStyleSheet(
                    "QAbstractItemView {"
                    f" background: {colors['PANEL']};"
                    f" color: {colors['HEADLINE']};"
                    " border: none; border-radius: 0; outline: 0;"
                    "}"
                )


def _clip_rounded(widget: QWidget, radius: int, *, translucent: bool) -> None:
    """Drop the square pixels outside the curve. Windows keeps those as a hard edge."""
    rect = widget.rect()
    if rect.width() < radius * 2 or rect.height() < radius * 2:
        return
    key = f"{int(rect.width())}x{int(rect.height())}x{int(radius)}"
    if widget.property("_vs_round_key") == key or widget.property("_vs_rounding"):
        return
    widget.setProperty("_vs_rounding", True)
    try:
        if translucent:
            widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            widget.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)
        widget.setMask(rounded_region(rect, radius))
        widget.setProperty("_vs_round_key", key)
    finally:
        widget.setProperty("_vs_rounding", False)


class _RoundedPopupClip(QObject):
    def eventFilter(self, watched, event):  # noqa: N802
        if isinstance(watched, QWidget):
            kind = event.type()
            name = str(watched.objectName() or "")
            if kind in (QEvent.Type.Show, QEvent.Type.Resize):
                radius = _POPUP_RADIUS.get(name)
                if radius and watched.isWindow():
                    _clip_rounded(watched, radius, translucent=True)
        return False


def install_rounded_frames(app: QApplication) -> None:
    app.setStyle(RoundedFrameStyle(_base_style_key()))
    clip = _RoundedPopupClip(app)
    app.installEventFilter(clip)
    app._videoseek_rounded_clip = clip  # type: ignore[attr-defined]
