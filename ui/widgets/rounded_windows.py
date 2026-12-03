"""Keep rounded chrome from showing the square edge underneath.

Qt ignores a radius that is larger than the widget, and Windows still clips
tooltips and frameless popups to a rectangle. The square edge then sits
outside the curve as a leftover line.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRect, QRectF, Qt
from PySide6.QtGui import QPainterPath, QRegion
from PySide6.QtWidgets import (
    QApplication,
    QProxyStyle,
    QPushButton,
    QStyle,
    QStyleFactory,
    QStyleHintReturnMask,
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
    "SearchableIdComboPopup": 12,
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


class _RoundedPopupClip(QObject):
    def eventFilter(self, watched, event):  # noqa: N802
        if event.type() in (QEvent.Type.Show, QEvent.Type.Resize) and isinstance(watched, QWidget):
            radius = _POPUP_RADIUS.get(str(watched.objectName() or ""))
            if radius and watched.isWindow() and not watched.property("_vs_rounding"):
                rect = watched.rect()
                if rect.width() >= radius * 2 and rect.height() >= radius * 2:
                    watched.setProperty("_vs_rounding", True)
                    try:
                        watched.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
                        watched.setMask(rounded_region(rect, radius))
                    finally:
                        watched.setProperty("_vs_rounding", False)
        return False


def install_rounded_frames(app: QApplication) -> None:
    app.setStyle(RoundedFrameStyle(_base_style_key()))
    clip = _RoundedPopupClip(app)
    app.installEventFilter(clip)
    app._videoseek_rounded_clip = clip  # type: ignore[attr-defined]
