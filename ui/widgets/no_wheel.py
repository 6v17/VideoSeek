"""Spin boxes, sliders, and combos that leave the wheel to the page."""

from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QSlider, QSpinBox


class _NoWheelMixin:
    def wheelEvent(self, event):  # noqa: N802
        event.ignore()


class NoWheelSpinBox(_NoWheelMixin, QSpinBox):
    pass


class NoWheelSlider(_NoWheelMixin, QSlider):
    pass


class NoWheelDoubleSpinBox(_NoWheelMixin, QDoubleSpinBox):
    pass


class NoWheelComboBox(_NoWheelMixin, QComboBox):
    pass
