"""Fluent busy / progress dialog (replaces native QProgressDialog chrome)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QProgressBar

from ui.dialogs.shell import VSDialogShell
from ui.widgets.layout import COMPONENT_SIZES


class AppBusyDialog(VSDialogShell):
    """Modal progress shell with title + status text + progress bar.

    There is no way out unless ``cancel_text`` is given: work that takes
    minutes then shows one button, and ``on_cancel`` hears when it is pressed.
    """

    def __init__(
        self,
        parent=None,
        *,
        title: str = "",
        label: str = "",
        maximum: int = 0,
        minimum_width: int = 420,
        cancel_text: str = "",
        on_cancel=None,
    ):
        super().__init__(
            parent,
            title=str(title or ""),
            body=str(label or ""),
            minimum_width=int(minimum_width),
            card_margins=(20, 18, 20, 18),
            card_spacing=14,
        )
        self._allow_close = False
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setObjectName("AppBusyDialog")
        # Hide title-bar close; Esc is ignored in reject().
        flags = self.windowFlags()
        flags &= ~Qt.WindowType.WindowCloseButtonHint
        flags &= ~Qt.WindowType.WindowContextHelpButtonHint
        self.setWindowFlags(flags)
        self._footer.hide()

        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("DialogBusyProgress")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(
            max(8, int(COMPONENT_SIZES.get("progress_bar_height", 18)) - 6)
        )
        self.content_layout.addWidget(self.progress_bar)
        self.setRange(0, int(maximum or 0))
        self._cancel_button = None
        if cancel_text:
            self._footer.show()
            self._cancel_button = self.add_footer_button(str(cancel_text), on_click=on_cancel)

    def set_cancelling(self, text: str = "") -> None:
        """A stop was asked for: the button waits with the work instead of asking twice."""
        if self._cancel_button is not None:
            self._cancel_button.setEnabled(False)
            if text:
                self._cancel_button.setText(str(text))

    def setLabelText(self, text: str) -> None:
        """QProgressDialog-compatible status update."""
        self.set_body(str(text or ""))

    def set_status(self, text: str) -> None:
        self.setLabelText(text)

    def setRange(self, minimum: int, maximum: int) -> None:
        lo = int(minimum or 0)
        hi = int(maximum or 0)
        if hi <= lo:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(lo, hi)

    def setValue(self, value: int) -> None:
        if self.progress_bar.maximum() <= self.progress_bar.minimum():
            return
        self.progress_bar.setValue(max(0, int(value)))

    def value(self) -> int:
        return int(self.progress_bar.value())

    def maximum(self) -> int:
        return int(self.progress_bar.maximum())

    def reject(self) -> None:
        if self._allow_close:
            super().reject()

    def accept(self) -> None:
        if self._allow_close:
            super().accept()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._allow_close:
            super().closeEvent(event)
            return
        event.ignore()

    def close(self) -> bool:
        self._allow_close = True
        self.hide()
        return super().close()
