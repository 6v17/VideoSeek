"""Keep combo fields from showing a square edge under the fill.

Frameless popups and tooltips stay rectangles. A rounded mask turns the
corner into a stair.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPalette, QRegion
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QProxyStyle,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleFactory,
    QStyleOptionViewItem,
    QToolButton,
    QWidget,
)

# Match RADIUS_MD in ui.widgets.styles.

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
    """Drop the native square button frame. Leave tooltips as a plain rectangle."""

    def __init__(self, key: str):
        super().__init__(key)

    def styleHint(self, hint, option=None, widget=None, returnData=None):  # noqa: N802
        if hint == QStyle.StyleHint.SH_ToolTip_Mask:
            return 0
        return super().styleHint(hint, option, widget, returnData)

    def pixelMetric(self, metric, option=None, widget=None):  # noqa: N802
        # Windows 11 measures the combo arrow with setPointSize(pointSize()).
        # A stylesheet font-size in pixels leaves pointSize() at -1 and warns
        # every time a dropdown opens.
        if (
            metric == QStyle.PixelMetric.PM_MenuButtonIndicator
            and widget is not None
            and widget.font().pointSize() <= 0
        ):
            return super().pixelMetric(metric, option, self._point_sized_probe(widget))
        return super().pixelMetric(metric, option, widget)

    def _point_sized_probe(self, widget):
        probe = getattr(self, "_point_sized_probe_widget", None)
        if probe is None:
            probe = QWidget()
            probe.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            self._point_sized_probe_widget = probe
        font = QFont(widget.font())
        pixel = font.pixelSize()
        if pixel <= 0:
            pixel = 14
        screen = widget.screen()
        dpi = float(screen.logicalDotsPerInch()) if screen is not None else 96.0
        font.setPointSizeF(max(1.0, pixel * 72.0 / max(dpi, 1.0)))
        probe.setFont(font)
        return probe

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
                    f" background: {colors.get('COMBO') or colors['FIELD']};"
                    f" color: {colors['HEADLINE']};"
                    " border: none; border-radius: 0; outline: 0;"
                    "}"
                )


class RoundedPopupFrame(QFrame):
    """Frameless popup filled as a rectangle. An integer mask cannot round a corner."""

    def __init__(self, parent=None, flags=Qt.WindowType.Widget):
        super().__init__(parent, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)

    def paintEvent(self, event):  # noqa: N802
        del event
        colors = _combo_colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors.get("COMBO") or colors["FIELD"]))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        painter.end()


def install_rounded_frames(app: QApplication) -> None:
    app.setStyle(RoundedFrameStyle(_base_style_key()))
