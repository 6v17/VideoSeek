"""Reusable page shell primitives (Phase 0 componentization).

See docs/pyside6_ui_architecture.md §9 for component ↔ objectName mapping and roadmap.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.button_roles import set_button_role
from ui.widgets.elevation import apply_elevation
from ui.widgets.layout import COMPONENT_SIZES

# QSS objectName variants (see ui/widgets/styles.py STYLE_TEMPLATE).
CARD_VARIANTS = {
    "panel": "PanelCard",
    "sub": "SubPanelCard",
    "notice": "NoticeCard",
    "dialog": "Card",
}


class VSCard(QFrame):
    """Styled content card with a standard inner layout.

    ``elevated`` attaches the drop shadow (``ui.widgets.elevation``). A widget
    that has a graphics effect is drawn, with everything inside it, into an
    offscreen pixmap first. Content that produces frames of its own, such as a
    web view, then stays on its last pixmap: the new frame is rendered, the
    pixmap is not refreshed. A card that fills a whole window gains nothing
    from the shadow, which ends up outside the window, so such a card passes
    ``elevated=False``.
    """

    def __init__(
        self,
        variant: str = "panel",
        margins: tuple[int, int, int, int] = (18, 18, 18, 18),
        spacing: int = 10,
        parent=None,
        *,
        object_name: str | None = None,
        elevated: bool = True,
    ):
        super().__init__(parent)
        resolved = (object_name or "").strip() or CARD_VARIANTS.get(variant, CARD_VARIANTS["panel"])
        self.setObjectName(resolved)
        if elevated:
            apply_elevation(self, 3 if variant == "dialog" else 1)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(*margins)
        self._layout.setSpacing(spacing)

    @property
    def content_layout(self) -> QVBoxLayout:
        return self._layout


_IDLE_STATUS = frozenset({"就绪", "Ready"})


class _CollapsingStatusLabel(QLabel):
    """Status line that disappears when the text is blank."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hold_tone = False

    def setText(self, text) -> None:  # noqa: N802
        value = "" if text is None else str(text)
        if self.objectName() == "LibraryStatusLine" and value.strip() in _IDLE_STATUS:
            value = ""
        if not self._hold_tone and str(self.property("tone") or ""):
            self.setProperty("tone", "")
            from ui.widgets.styles import repolish_widget

            repolish_widget(self)
        super().setText(value)
        self.setVisible(bool(value.strip()))

    def show_line(self, text, tone: str = "") -> None:
        """Show ``text``. ``tone="warn"`` colors the words; the row stays unfilled."""
        next_tone = str(tone or "")
        self._hold_tone = True
        try:
            if str(self.property("tone") or "") != next_tone:
                self.setProperty("tone", next_tone)
                from ui.widgets.styles import repolish_widget

                repolish_widget(self)
            self.setText(text)
        finally:
            self._hold_tone = False


class VSProgressStatusRow(QWidget):
    """Horizontal progress bar + status label (library indexing, link build, etc.)."""

    def __init__(self, parent=None, *, progress_text_visible: bool = True, line: bool = False):
        super().__init__(parent)
        self._line = bool(line)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)

        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("StatusProgressBar")
        self.progress_bar.setVisible(False)
        self.progress_bar.setTextVisible(progress_text_visible)
        self.progress_bar.setFixedHeight(COMPONENT_SIZES["progress_bar_height"])
        self.progress_bar.setMinimumWidth(COMPONENT_SIZES["progress_bar_min_width"])

        self.status_label = _CollapsingStatusLabel()
        self.status_label.setObjectName("LibraryStatusLine" if self._line else "StatusLabel")
        self.status_label.setWordWrap(True)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.status_label.setText("")

        row.addWidget(self.progress_bar, 1)
        row.addWidget(self.status_label, 1)

    @property
    def lbl_status(self) -> QLabel:
        return self.status_label

    def set_progress_visible(self, visible: bool) -> None:
        self.progress_bar.setVisible(visible)

    def set_progress_value(self, value: int) -> None:
        self.progress_bar.setValue(value)

    def set_status_text(self, text: str, *, tone: str = "") -> None:
        if self._line:
            self.status_label.show_line(text, tone)
            return
        self.status_label.setText(text)


def make_runtime_inline_tip(parent=None) -> tuple[QFrame, QLabel, QPushButton]:
    """Compact status chip: icon, one short line, one action. Lives in the top bar."""
    frame = QFrame(parent)
    frame.setObjectName("RuntimeInlineTip")
    frame.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    layout = QHBoxLayout(frame)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    layout.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    mark = QLabel("!", frame)
    mark.setObjectName("RuntimeInlineTipMark")
    mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
    mark.setFixedSize(16, 16)
    label = _ElidedLine(frame)
    label.setObjectName("RuntimeInlineTipText")
    label.setMaximumWidth(240)
    label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
    label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
    action = QPushButton(frame)
    set_button_role(action, "AccentGhostButton", chrome="textLink")
    action.setCursor(Qt.CursorShape.PointingHandCursor)
    action.setFlat(True)
    action.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    layout.addWidget(mark, 0, Qt.AlignmentFlag.AlignVCenter)
    layout.addWidget(label, 0, Qt.AlignmentFlag.AlignVCenter)
    layout.addWidget(action, 0, Qt.AlignmentFlag.AlignVCenter)
    frame.hide()
    return frame, label, action


def make_runtime_banner(parent=None) -> tuple[QFrame, QLabel]:
    """Runtime / indexing banner frame (#RuntimeBanner) with a text label."""
    frame = QFrame(parent)
    frame.setObjectName("RuntimeBanner")
    layout = QHBoxLayout(frame)
    layout.setContentsMargins(12, 8, 12, 8)
    layout.setSpacing(8)
    label = QLabel(frame)
    label.setObjectName("RuntimeBannerText")
    label.setWordWrap(True)
    layout.addWidget(label, 1)
    return frame, label


class PageHeader(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PageHeader")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        title_block = QWidget()
        title_col = QVBoxLayout(title_block)
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(4)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(10)
        self.title = QLabel()
        self.title.setObjectName("PageTitle")
        self.badge = QLabel()
        self.badge.setObjectName("PageTitleBadge")
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.hide()
        title_row.addWidget(self.title, 0)
        title_row.addWidget(self.badge, 0)
        title_row.addStretch(1)
        title_col.addLayout(title_row)

        self.subtitle = QLabel()
        self.subtitle.setObjectName("PageSubtitle")
        self.subtitle.setWordWrap(True)
        self.subtitle.hide()
        title_col.addWidget(self.subtitle)

        layout.addWidget(title_block, 1)

    def set_badge(self, text: str = "", *, visible: bool | None = None) -> None:
        label = str(text or "").strip()
        self.badge.setText(label)
        show = bool(label) if visible is None else bool(visible)
        self.badge.setVisible(show and bool(label))


class _ElidedLine(QLabel):
    """One line that keeps the full string in ``text()`` and elides what is drawn."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full = ""
        self.setWordWrap(False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def setText(self, text) -> None:  # noqa: N802
        self._full = "" if text is None else str(text)
        self.setToolTip(self._full)
        self._elide()

    def text(self) -> str:  # noqa: N802
        return self._full

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        width = max(0, int(self.width()) - 2)
        if width <= 1:
            super().setText(self._full)
            return
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, width)
        if super().text() != shown:
            super().setText(shown)


class TopBar(QFrame):
    """46px window bar: page title on the left, icon actions on the right."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TopBar")
        self.setFixedHeight(46)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 10, 0)
        layout.setSpacing(8)

        text_block = QWidget()
        text_col = QVBoxLayout(text_block)
        text_col.setContentsMargins(0, 4, 0, 4)
        text_col.setSpacing(0)
        text_col.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.title = _ElidedLine()
        self.title.setObjectName("TopBarTitle")
        self.subtitle = _ElidedLine()
        self.subtitle.setObjectName("TopBarSubtitle")
        self.subtitle.hide()
        text_col.addWidget(self.title)
        text_col.addWidget(self.subtitle)

        self.badge = QLabel()
        self.badge.setObjectName("PageTitleBadge")
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.hide()

        layout.addWidget(text_block, 1)
        layout.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)

        self.btn_help = self._icon_button()
        self.btn_github = self._icon_button()
        self.btn_theme = self._icon_button()
        for button in (self.btn_help, self.btn_github, self.btn_theme):
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)

    def place_status_tip(self, tip: QWidget) -> None:
        """Put the runtime chip on the right, before the icon buttons."""
        layout = self.layout()
        index = layout.indexOf(self.btn_help)
        if index < 0:
            layout.addWidget(tip, 0, Qt.AlignmentFlag.AlignVCenter)
        else:
            layout.insertWidget(index, tip, 0, Qt.AlignmentFlag.AlignVCenter)

    @staticmethod
    def _icon_button() -> QToolButton:
        button = QToolButton()
        button.setObjectName("TopBarIconButton")
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setIconSize(QSize(18, 18))
        button.setFixedSize(32, 32)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return button

    def set_heading(self, title: str, subtitle: str = "", badge: str = "", badge_tip: str = "") -> None:
        del subtitle
        self.title.setText(title or "")
        self.subtitle.hide()
        badge = str(badge or "").strip()
        self.badge.setText(badge)
        self.badge.setToolTip(badge_tip or "")
        self.badge.setVisible(bool(badge))


class PageScaffold(QWidget):
    """Page shell: header + vertical content area with consistent spacing."""

    def __init__(self, parent=None):
        super().__init__(parent)
        gap = int(COMPONENT_SIZES["card_gap"])
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(gap)
        self.header = PageHeader()
        outer.addWidget(self.header)
        self.content_host = QWidget()
        self.content_layout = QVBoxLayout(self.content_host)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(gap)
        outer.addWidget(self.content_host, 1)

    def hide_title_card(self) -> None:
        """Page title lives in the window top bar."""
        self.header.hide()
