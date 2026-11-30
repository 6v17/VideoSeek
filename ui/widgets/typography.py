"""Type stacks for the Widgets shell.

Prose is Chinese-first so a row of mixed Chinese and English stays one size.
Digits use Consolas at a weight that face actually has (400 or 700). A 500/600
request makes Qt drop Consolas and fall back to YaHei, and then 1 and 8 have
different widths.
"""

from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QTableWidgetItem

FONT_UI = '"Microsoft YaHei UI", "Segoe UI"'
FONT_TABULAR = 'Consolas, "Microsoft YaHei UI", monospace'


def tabular_qfont() -> QFont:
    font = QFont("Consolas")
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setWeight(QFont.Weight.Normal)
    return font


def apply_tabular_item(item: QTableWidgetItem) -> QTableWidgetItem:
    item.setFont(tabular_qfont())
    return item
