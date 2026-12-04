"""Spin boxes, sliders, and combos that leave the wheel to the page.

Number fields use full-height minus and plus buttons instead of the native
stacked arrows, which are too small to hit.
"""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QDoubleSpinBox, QSlider, QSpinBox, QToolButton


class _NoWheelMixin:
    def wheelEvent(self, event):  # noqa: N802
        event.ignore()


class _NumberStepper:
    """Minus on the left, plus on the right, both as tall as the field."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setProperty("stepper", True)
        self._step_down = self._make_step_button("-", -1)
        self._step_up = self._make_step_button("+", 1)
        edit = self.lineEdit()
        edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        edit.installEventFilter(self)
        self.valueChanged.connect(self._sync_step_buttons)
        self._sync_step_buttons()

    def _make_step_button(self, text: str, delta: int) -> QToolButton:
        button = QToolButton(self)
        button.setObjectName("NumberStepButton")
        button.setText(text)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setAutoRepeat(True)
        button.setAutoRepeatDelay(350)
        button.setAutoRepeatInterval(80)
        button.clicked.connect(lambda _checked=False, step=delta: self.stepBy(step))
        return button

    def _step_side(self) -> int:
        height = self.height() if self.height() > 8 else 32
        width = self.width() if self.width() > 8 else height * 4
        # Keep a gap for the digits; the rest of the field is the hit target.
        cap = max(16, (width - 28) // 2)
        return max(16, min(height, cap))

    def _place_step_buttons(self) -> None:
        if not hasattr(self, "_step_down"):
            return
        side = self._step_side()
        frame = 1
        inner_h = max(1, self.height() - frame * 2)
        self._step_down.setGeometry(frame, frame, side, inner_h)
        self._step_up.setGeometry(self.width() - frame - side, frame, side, inner_h)
        self._step_down.raise_()
        self._step_up.raise_()
        self.lineEdit().setTextMargins(side, 0, side, 0)

    def _sync_step_buttons(self, *_args) -> None:
        if not hasattr(self, "_step_down"):
            return
        self._step_down.setEnabled(self.value() > self.minimum())
        self._step_up.setEnabled(self.value() < self.maximum())

    def _set_step_focused(self, focused: bool) -> None:
        want = "true" if focused else "false"
        if str(self.property("focused") or "") == want:
            return
        self.setProperty("focused", want)
        from ui.widgets.styles import repolish_widget

        repolish_widget(self)

    def setRange(self, min_value, max_value) -> None:  # noqa: N802
        super().setRange(min_value, max_value)
        self._sync_step_buttons()

    def setMinimum(self, value) -> None:  # noqa: N802
        super().setMinimum(value)
        self._sync_step_buttons()

    def setMaximum(self, value) -> None:  # noqa: N802
        super().setMaximum(value)
        self._sync_step_buttons()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place_step_buttons()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._place_step_buttons()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self.lineEdit() and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self._set_step_focused(event.type() == QEvent.Type.FocusIn)
        return super().eventFilter(watched, event)


class NoWheelSpinBox(_NumberStepper, _NoWheelMixin, QSpinBox):
    pass


class NoWheelSlider(_NoWheelMixin, QSlider):
    pass


class NoWheelDoubleSpinBox(_NumberStepper, _NoWheelMixin, QDoubleSpinBox):
    pass


class NoWheelComboBox(_NoWheelMixin, QComboBox):
    pass
