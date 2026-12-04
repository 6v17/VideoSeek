"""Image thumb, scope picker, and the one-line hints on the search card."""

import os

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from ui.widgets.button_roles import set_button_role
from ui.widgets.rounded_windows import RoundedPopupFrame
from ui.widgets.styles import repolish_widget

class _ElidedHint(QLabel):
    """Single-line status next to the search tabs.

    Asks the layout for the full-text width first (Preferred). If the row is tight,
    minimum width can shrink to 0 and the text is ellipsized. Do not elide against a
    zero width before the first layout pass — that collapses sizeHint to empty and
    the model label disappears forever beside ``_header_pad``.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StatusHint")
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(20)
        self.setMinimumWidth(0)
        self._full = ""

    def sizeHint(self):  # noqa: N802 — Qt API
        fm = self.fontMetrics()
        text = self._full or " "
        return QSize(fm.horizontalAdvance(text) + 8, self.height() or 20)

    def minimumSizeHint(self):  # noqa: N802 — Qt API
        return QSize(0, self.height() or 20)

    def setText(self, text: str) -> None:  # noqa: N802 — Qt API
        self._full = str(text or "")
        self.setToolTip(self._full)
        self.updateGeometry()
        self._elide()

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        width = max(0, int(self.width()) - 4)
        if width <= 1:
            # Not laid out yet — keep full text so sizeHint stays meaningful.
            super().setText(self._full)
            return
        super().setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, width))


class _ElidedPathLabel(QLabel):
    """Single-line path. The middle is elided; the tooltip keeps the full address."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ImageQueryPath")
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(32)
        self.setMinimumWidth(0)
        self._full = ""
        self.hide()

    def set_path(self, path: str) -> None:
        self._full = str(path or "").strip()
        self.setToolTip(self._full)
        self.setVisible(bool(self._full))
        self._elide()

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        if not self._full:
            super().setText("")
            return
        width = max(0, self.width() - 4)
        super().setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle, width))


class ImageQueryThumb(QFrame):
    """Compact image query. Click, drop, and paste stay on the existing handlers."""

    image_clear_requested = Signal()
    _HEIGHT = 48
    _PREVIEW_MAX = 280
    _EMPTY_CAPTION = "选择图片 / 拖入图片"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ImageQueryInput")
        self.setProperty("filled", False)
        self.setFixedHeight(self._HEIGHT)
        self.setMinimumWidth(220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._source: QPixmap | None = None
        self._hint = ""
        self._caption = self._EMPTY_CAPTION
        self._file_path = ""
        self._preview: QFrame | None = None
        self._preview_label: QLabel | None = None
        self._path_label: _ElidedPathLabel | None = None

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 6, 4)
        row.setSpacing(8)

        self._thumb = QLabel()
        self._thumb.setObjectName("ImageQueryThumbPic")
        self._thumb.setFixedSize(40, 36)
        self._thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._thumb.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._thumb.hide()

        self._text = QLabel(self._caption)
        self._text.setObjectName("ImageQueryInputText")
        self._text.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._clear = QPushButton("×")
        set_button_role(self._clear, "GhostButton", chrome="imageClear")
        self._clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._clear.setFixedSize(22, 22)
        self._clear.setToolTip("移除图片")
        self._clear.hide()
        self._clear.clicked.connect(lambda _checked=False: self.image_clear_requested.emit())

        row.addWidget(self._thumb, 0)
        row.addWidget(self._text, 1)
        row.addWidget(self._clear, 0)
        self._show_caption()

    def set_path(self, path: str) -> None:
        self._file_path = str(path or "").strip()
        if self._path_label is not None:
            self._path_label.set_path("")
        if self._source is not None and not self._source.isNull():
            self._show_filled()

    def set_caption(self, text: str) -> None:
        self._caption = str(text or "").strip() or self._EMPTY_CAPTION
        if self._source is None or self._source.isNull():
            self._show_caption()

    def set_clear_tip(self, text: str) -> None:
        self._clear.setToolTip(str(text or "").strip() or "移除图片")

    def apply_bar_height(self, height: int) -> None:
        """Stay about one and a half times a normal field, not the full query row."""
        del height
        self._HEIGHT = 48
        self.setFixedHeight(self._HEIGHT)
        self._thumb.setFixedSize(40, 36)
        if self._source is not None and not self._source.isNull():
            self._show_filled()
        else:
            self._show_caption()

    def setText(self, text: str) -> None:  # noqa: N802 — kept for the existing drop hint
        self._hint = str(text or "")
        self.setToolTip(self._hint)
        if self._source is None or self._source.isNull():
            self._text.setToolTip(self._hint)

    def clear(self) -> None:  # noqa: N802 — Qt-style API used by the window
        self._source = None
        self._file_path = ""
        self._hide_preview()
        if self._path_label is not None:
            self._path_label.set_path("")
        self._show_caption()

    def setPixmap(self, pixmap: QPixmap) -> None:  # noqa: N802 — Qt-style API used by the window
        self._source = QPixmap(pixmap) if pixmap is not None else QPixmap()
        if self._source.isNull():
            self._show_caption()
            return
        self._show_filled()

    def pixmap(self) -> QPixmap:  # noqa: N802 — Qt-style API used by the window
        if self._source is not None and not self._source.isNull():
            return self._source
        return QPixmap()

    def _show_caption(self) -> None:
        self._thumb.hide()
        self._clear.hide()
        self._text.setToolTip(self._hint)
        self.setProperty("filled", False)
        repolish_widget(self)
        self._elide_text()

    def _show_filled(self) -> None:
        self._text.setToolTip(self._file_path or self._hint)
        thumb = self._source.scaled(
            40,
            36,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._thumb.setPixmap(thumb)
        self._thumb.show()
        self._clear.show()
        self.setProperty("filled", True)
        repolish_widget(self)
        self._elide_text()

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().resizeEvent(event)
        self._elide_text()

    def _elide_text(self) -> None:
        filled = self._source is not None and not self._source.isNull()
        full = os.path.basename(self._file_path) if filled and self._file_path else self._caption
        width = self._text.width()
        if width < 24:
            width = max(24, self.width() - (70 if filled else 28))
        shown = self._text.fontMetrics().elidedText(
            full,
            Qt.TextElideMode.ElideMiddle if filled else Qt.TextElideMode.ElideRight,
            width,
        )
        self._text.setText(shown)

    def enterEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().enterEvent(event)
        self._show_preview()

    def leaveEvent(self, event) -> None:  # noqa: N802 — Qt API
        self._hide_preview()
        super().leaveEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802 — Qt API
        self._hide_preview()
        super().hideEvent(event)

    def _ensure_preview(self) -> QFrame:
        host = self.window() or self
        preview = self._preview
        if preview is not None and preview.parentWidget() is host:
            return preview
        if preview is not None:
            preview.hide()
            preview.deleteLater()
        preview = RoundedPopupFrame(
            host,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        preview.setObjectName("ImageQueryPreview")
        preview.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        preview.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout = QVBoxLayout(preview)
        layout.setContentsMargins(8, 8, 8, 8)
        label = QLabel(preview)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)
        preview.hide()
        self._preview = preview
        self._preview_label = label
        return preview

    def _show_preview(self) -> None:
        if self._source is None or self._source.isNull() or not self.isVisible():
            return
        preview = self._ensure_preview()
        label = self._preview_label
        if label is None:
            return
        shown = self._source.scaled(
            self._PREVIEW_MAX,
            self._PREVIEW_MAX,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        label.setPixmap(shown)
        preview.adjustSize()
        origin = self.mapToGlobal(QPoint(0, self.height() + 6))
        preview.move(origin)
        preview.show()
        preview.raise_()

    def _hide_preview(self) -> None:
        if self._preview is not None:
            self._preview.hide()


class SearchScopeSelect(QComboBox):
    """Read-only combobox look; click opens the video scope editor."""

    editor_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SearchModeSelect")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_display_text(self, text: str, *, tooltip: str = "") -> None:
        blocked = self.blockSignals(True)
        self.clear()
        if text:
            self.addItem(text)
            self.setCurrentIndex(0)
        self.setToolTip(tooltip or text)
        self.blockSignals(blocked)

    def showPopup(self) -> None:
        self.editor_requested.emit()

    def wheelEvent(self, event) -> None:
        event.ignore()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (
            Qt.Key.Key_Up,
            Qt.Key.Key_Down,
            Qt.Key.Key_PageUp,
            Qt.Key.Key_PageDown,
            Qt.Key.Key_Space,
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
        ):
            self.editor_requested.emit()
            return
        super().keyPressEvent(event)

