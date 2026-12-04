"""Row-height wheel scrolling for spec-backed tables.

``table_wheel_pixel_delta`` stays importable without PySide6.
``apply_table_wheel`` loads Qt only when a table actually scrolls.
"""

from __future__ import annotations

# One mouse-wheel notch should move about one row (search thumbs are tall).
WHEEL_ROWS_PER_NOTCH = 1
WHEEL_MAX_ROWS = 2


def table_wheel_pixel_delta(pixel_y: int, angle_y: int, *, row_height: int) -> int:
    """Convert a wheel tick into pixels. Caps huge precision-touchpad bursts."""
    row = max(12, int(row_height))
    pixel = int(pixel_y or 0)
    angle = int(angle_y or 0)
    if pixel:
        # Touchpads often report large pixelDelta; never jump more than the cap.
        delta = pixel
    elif angle:
        delta = int(round(angle / 120.0 * WHEEL_ROWS_PER_NOTCH * row))
        if delta == 0:
            delta = row if angle > 0 else -row
    else:
        return 0
    cap = WHEEL_MAX_ROWS * row
    return max(-cap, min(cap, delta))


def apply_table_wheel(view, event) -> bool:
    """Scroll ``view`` by its row height. False means the base class should take the event."""
    from PySide6.QtWidgets import QAbstractItemView

    bar = view.verticalScrollBar()
    if bar is None or bar.maximum() <= 0:
        return False
    row_height = int(getattr(view, "_display_row_height", None) or view.spec.row_height or 24)
    delta = table_wheel_pixel_delta(
        int(event.pixelDelta().y()),
        int(event.angleDelta().y()),
        row_height=row_height,
    )
    if delta == 0:
        return False
    if view.verticalScrollMode() != QAbstractItemView.ScrollMode.ScrollPerPixel:
        row = max(12, row_height)
        steps = int(round(delta / row)) or (1 if delta > 0 else -1)
        delta = steps
    old = int(bar.value())
    bar.setValue(old - delta)
    if int(bar.value()) == old:
        event.ignore()
        return True
    event.accept()
    return True
