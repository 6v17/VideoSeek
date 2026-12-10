"""Search-result thumbnail grid (optional view alongside ResultTable)."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from shiboken6 import isValid
from PySide6.QtGui import QCursor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.button_roles import set_button_role
from ui.widgets.search_action_icons import (
    basket_icon,
    export_icon,
    folder_icon,
    play_icon,
    still_icon,
    target_icon,
)
from ui.widgets.search_result_table_model import group_badge_text, group_subtitle_text
from ui.widgets.styles import repolish_widget
from src.app.path_display import readable_media_location, video_display_name
from src.domain.search_hit import coerce_search_hit
from src.services.search_locate import format_clip_score_percent, resolve_clip_confidence_label
from ui.views.table_views import format_time_range as _format_time_range
from ui.widgets.thumb_cell import fit_thumb_pixmap, make_thumb_label

_OVERLAY_HIDE_DELAY_MS = 120
_OVERLAY_SHOW_DELAY_MS = 140

# Preferred card at 100%. Narrower panes shrink toward the scaled minimum, and
# the column count steps through 2 before it jumps to 3.
_CARD_WIDTH = 240
_CARD_MIN = 232
_CARD_SPACING = 12
_GRID_BOTTOM_PAD = 20
_THUMB_HEIGHT = 168
RESULT_SCALE_MIN = 70
RESULT_SCALE_MAX = 160
RESULT_SCALE_DEFAULT = 100


def clamp_result_scale_percent(value, *, snap: bool = False) -> int:
    """Keep a result-card size inside 70–160%. Persisted values snap to 10% steps."""
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        number = RESULT_SCALE_DEFAULT
    number = max(RESULT_SCALE_MIN, min(RESULT_SCALE_MAX, number))
    if snap:
        number = int(round(number / 10.0) * 10)
        number = max(RESULT_SCALE_MIN, min(RESULT_SCALE_MAX, number))
    return number


def grid_metrics(scale_percent: int = RESULT_SCALE_DEFAULT) -> tuple[int, int, int]:
    """Preferred card width, minimum card width, and thumb height at this size."""
    factor = clamp_result_scale_percent(scale_percent) / 100.0
    card_w = max(160, int(round(_CARD_WIDTH * factor)))
    card_min = max(148, int(round(_CARD_MIN * factor)))
    thumb_h = max(int(round(120 * factor)), int(round(card_w * 9 / 16)))
    return card_w, card_min, thumb_h


def grid_column_plan(viewport_width: int, scale_percent: int = RESULT_SCALE_DEFAULT) -> tuple[int, int, int]:
    """Return column count, card width, and thumb height for the results pane."""
    card_pref, card_min, _preferred_thumb = grid_metrics(scale_percent)
    factor = clamp_result_scale_percent(scale_percent) / 100.0
    usable = max(1, int(viewport_width) - 16)
    natural = max(1, (usable + _CARD_SPACING) // (card_pref + _CARD_SPACING))
    cols = natural
    # Preferred width alone skips 2 columns (476–611px used to stay at 1).
    if usable >= card_min * 2 + _CARD_SPACING:
        cols = max(cols, 2)
    if usable >= card_min * 3 + _CARD_SPACING * 2:
        cols = max(cols, 3)
    max_cols = max(1, (usable + _CARD_SPACING) // (card_min + _CARD_SPACING))
    cols = min(cols, max_cols)
    gaps = max(0, cols - 1) * _CARD_SPACING
    card_w = min(card_pref, max(card_min, (usable - gaps) // cols))
    while cols > 1 and card_w * cols + gaps > usable:
        cols -= 1
        gaps = max(0, cols - 1) * _CARD_SPACING
        card_w = min(card_pref, max(card_min, (usable - gaps) // max(1, cols)))
    thumb_h = max(int(round(120 * factor)), int(round(card_w * 9 / 16)))
    return cols, card_w, thumb_h


def scaled_icon_button(base_side: int, base_icon: int, current: int, baseline: int) -> tuple[int, int]:
    """Grow with the card or row. Never shrink below the 100% size.

    A small thumbnail is still glanceable. A button smaller than the default
    stop is not.
    """
    factor = max(1, int(current)) / max(1, int(baseline))
    side = max(int(base_side), int(round(int(base_side) * factor)))
    icon = max(int(base_icon), int(round(int(base_icon) * factor)))
    icon = min(icon, max(int(base_icon), side - 6))
    return side, icon


def overlay_button_size(thumb_h: int) -> tuple[int, int]:
    """Grid hover buttons. 24px with a 16px glyph on the 100% thumbnail."""
    baseline = grid_metrics(RESULT_SCALE_DEFAULT)[2]
    return scaled_icon_button(_OVERLAY_BUTTON_HEIGHT, 16, thumb_h, baseline)


def grid_thumb_pixel_size(scale_percent: int = RESULT_SCALE_DEFAULT) -> tuple[int, int]:
    """Decode size for a grid card, in physical pixels so 150% scaling stays sharp."""
    from ui.widgets.thumb_cell import screen_thumb_scale

    factor = clamp_result_scale_percent(scale_percent) / 100.0
    scale = screen_thumb_scale()
    return (
        int(round((_CARD_WIDTH - 8) * factor * scale)),
        int(round(_THUMB_HEIGHT * factor * scale)),
    )


def preview_action_metrics(
    widths: list[int],
    available: int,
    gap: int = 4,
    floors: list[int] | None = None,
) -> tuple[list[int], list[list[int]]]:
    """One row when the labels fit, otherwise two. Each button keeps its own width.

    English words are not the same length. Stretching every button to the longest
    label pushes the last one off a narrow card. The lower row is the longer one,
    so five buttons sit like inverted Olympic rings: two centered above three.
    """
    count = len(widths)
    if count <= 0:
        return [], []
    sizes = [max(1, int(width)) for width in widths]
    if floors is None:
        limits = list(sizes)
    else:
        limits = [min(sizes[index], max(1, int(floor))) for index, floor in enumerate(floors)]
    gap = max(0, int(gap))
    available = max(1, int(available))

    def span(indexes: list[int], values: list[int]) -> int:
        if not indexes:
            return 0
        return sum(values[index] for index in indexes) + gap * (len(indexes) - 1)

    if span(list(range(count)), sizes) <= available or count == 1:
        rows = [list(range(count))]
    else:
        bottom = (count + 1) // 2
        top = count - bottom
        rows = [list(range(top)), list(range(top, count))] if top else [list(range(count))]

    fitted = list(sizes)
    for row in rows:
        overflow = span(row, fitted) - available
        if overflow <= 0:
            continue
        slack = [fitted[index] - limits[index] for index in row]
        total_slack = sum(slack)
        if total_slack <= 0:
            continue
        if overflow >= total_slack:
            for index in row:
                fitted[index] = limits[index]
            continue
        removed = 0
        for offset, index in enumerate(row):
            take = int(overflow * slack[offset] / total_slack)
            fitted[index] -= take
            removed += take
        leftover = overflow - removed
        for index in row:
            if leftover <= 0:
                break
            room = fitted[index] - limits[index]
            step = min(room, leftover)
            fitted[index] -= step
            leftover -= step
    return fitted, rows


def _fallback_text(texts: dict, key: str, zh_text: str, en_text: str) -> str:
    if key in texts:
        return str(texts[key])
    return en_text if str(texts.get("delete", "")).lower() == "delete" else zh_text


_OVERLAY_BUTTON_HEIGHT = 24
_OVERLAY_ICON = "#f2f2f2"
_OVERLAY_ICON_ACTIVE = "#ffffff"
_OVERLAY_ICON_DISABLED = "#8d8d8d"


def _overlay_icons() -> dict[str, QIcon]:
    """Light strokes on the dark scrim. The glyph is the action."""
    kwargs = {
        "color": _OVERLAY_ICON,
        "disabled": _OVERLAY_ICON_DISABLED,
        "active": _OVERLAY_ICON_ACTIVE,
        "size": 32,
    }
    return {
        "preview": play_icon(**kwargs),
        "track": target_icon(**kwargs),
        "locate": folder_icon(**kwargs),
        "export": export_icon(**kwargs),
        "add": basket_icon(**kwargs),
        "open": still_icon(**kwargs),
    }


_OVERLAY_ICONS: dict[str, QIcon] | None = None


def _overlay_icon(key: str) -> QIcon:
    global _OVERLAY_ICONS
    if _OVERLAY_ICONS is None:
        _OVERLAY_ICONS = _overlay_icons()
    return _OVERLAY_ICONS[key]


def _overlay_action_button(icon: QIcon, tip: str, key: str) -> QPushButton:
    """Square icon control. The words live in the tooltip, not on the button."""
    button = QPushButton()
    set_button_role(button, "GhostButton", chrome="gridOverlay")
    button.setProperty("gridAction", key)
    button.setIcon(icon)
    button.setIconSize(QSize(16, 16))
    button.setToolTip(tip)
    button.setAccessibleName(tip)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.setAutoDefault(False)
    button.setDefault(False)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFixedSize(_OVERLAY_BUTTON_HEIGHT, _OVERLAY_BUTTON_HEIGHT)
    return button


class ResultGridCard(QFrame):
    """One hit: thumbnail, name, time, score. Hover shows the action buttons."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ResultGridCard")
        self.setProperty("selected", False)
        # Whole-card :hover restyles every child while the pointer crosses the grid.
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        self.setFixedWidth(_CARD_WIDTH)

        self._video_path = ""
        self._start_sec = 0.0
        self._preview_sec = 0.0
        self._end_sec = 0.0
        self._match_kind = "frame"
        self._score = 0.0
        self._on_preview = None
        self._on_locate = None
        self._on_export = None
        self._on_deep_locate = None
        self._on_add_to_shot_list = None
        self._source_pixmap = None
        self._on_select = None
        self._on_open_group = None
        self._group_id: int | None = None
        self._title_full = ""
        self._overlay_wanted = False
        self._logical_index: int | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(6)

        self.thumb_wrap = QFrame()
        self.thumb_wrap.setObjectName("ResultGridThumb")
        self.thumb_wrap.setFixedHeight(_THUMB_HEIGHT)
        self.thumb_wrap.setMouseTracking(True)
        # Hover is tracked on thumb_wrap only. Overlay is a child, so moving onto
        # buttons does not leave the wrap (unlike opacity effects on the overlay).
        self.thumb_wrap.installEventFilter(self)
        thumb_grid = QGridLayout(self.thumb_wrap)
        thumb_grid.setContentsMargins(0, 0, 0, 0)
        thumb_grid.setSpacing(0)

        self.thumb_label = make_thumb_label(text="…")
        self.thumb_label.setMinimumHeight(_THUMB_HEIGHT)
        self.thumb_label.setMaximumHeight(_THUMB_HEIGHT)
        self.thumb_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.thumb_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.rank_label = QLabel(self.thumb_wrap)
        self.rank_label.setObjectName("ResultGridRank")
        self.rank_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.rank_label.setFixedSize(22, 22)
        self.rank_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        # Absolute overlay (not layout-managed) so show/hide always covers the thumb.
        # No opacity effect on this frame — effects here steal hover and flicker buttons away.
        self.action_overlay = QFrame(self.thumb_wrap)
        self.action_overlay.setObjectName("ResultGridActionOverlay")
        self.action_overlay.hide()

        self.action_buttons = QWidget(self.action_overlay)
        self.action_buttons.setObjectName("ResultGridActions")
        self.action_buttons.hide()
        self._overlay_buttons: list[QPushButton] = []
        self._actions_ready = False
        self._pending_action_texts: dict | None = None

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._hide_overlay_now)
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(_OVERLAY_SHOW_DELAY_MS)
        self._hover_timer.timeout.connect(self._show_overlay_now)
        # Loading placeholder: breathe the thumb background until the frame lands.
        self._shimmer_timer = QTimer(self)
        self._shimmer_timer.setInterval(650)
        self._shimmer_timer.timeout.connect(self._toggle_shimmer)
        self._shimmer_phase = False

        thumb_grid.addWidget(self.thumb_label, 0, 0)
        root.addWidget(self.thumb_wrap)

        self.title_label = QLabel()
        self.title_label.setObjectName("ResultGridTitle")
        self.title_label.setWordWrap(False)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.title_label.setFixedHeight(self.title_label.fontMetrics().height() + 4)
        self.title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        root.addWidget(self.title_label)

        line_h = self.fontMetrics().height() + 2
        self.meta_row = QWidget()
        self.meta_row.setFixedHeight(line_h)
        meta_layout = QHBoxLayout(self.meta_row)
        meta_layout.setContentsMargins(4, 0, 4, 0)
        meta_layout.setSpacing(6)
        self.badge_label = QLabel()
        self.badge_label.setObjectName("ResultGridGroupBadge")
        self.badge_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.badge_label.setFixedHeight(line_h)
        self.badge_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.badge_label.hide()
        self.badge_label.installEventFilter(self)
        self.meta_label = QLabel()
        self.meta_label.setObjectName("ResultGridMeta")
        self.meta_label.setWordWrap(False)
        self.meta_label.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        self.meta_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.meta_label.setFixedHeight(line_h)
        self.meta_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        meta_layout.addWidget(self.badge_label, 0)
        meta_layout.addWidget(self.meta_label, 1)
        root.addWidget(self.meta_row)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh_title_elide()
        self._layout_thumb_chrome()

    def eventFilter(self, watched, event):
        badge = getattr(self, "badge_label", None)
        if badge is not None and watched is badge and event.type() == QEvent.Type.MouseButtonRelease:
            if (
                event.button() == Qt.MouseButton.LeftButton
                and self._group_id is not None
                and self._on_open_group is not None
            ):
                self._on_open_group(int(self._group_id))
                return True
        thumb_wrap = getattr(self, "thumb_wrap", None)
        if thumb_wrap is not None and watched is thumb_wrap:
            et = event.type()
            if et == QEvent.Type.Enter:
                self._set_hovered(True)
                self._request_overlay(True)
            elif et == QEvent.Type.Leave:
                self._set_hovered(False)
                self._request_overlay(False)
        return super().eventFilter(watched, event)

    def _layout_thumb_chrome(self) -> None:
        rect = self.thumb_wrap.rect()
        if rect.width() <= 1 or rect.height() <= 1:
            return
        self.action_overlay.setGeometry(rect)
        self.rank_label.move(6, 6)
        self.rank_label.raise_()
        if self._actions_ready and self._overlay_buttons:
            self._fit_overlay_actions(rect.width())
        if self.action_overlay.isVisible():
            self.action_overlay.raise_()
            self.action_buttons.raise_()
            self.rank_label.raise_()

    def _fit_rank_label(self, rank: int) -> None:
        """The badge used to be 22px wide, so 3991 painted as 991."""
        text = str(int(rank))
        self.rank_label.setText(text)
        width = self.rank_label.fontMetrics().horizontalAdvance(text) + 12
        self.rank_label.setFixedSize(max(22, width), 22)

    def _set_title_text(self, text: str, tooltip: str) -> None:
        self._title_full = str(text or "")
        self.title_label.setToolTip(tooltip or self._title_full)
        self._refresh_title_elide()

    def _refresh_title_elide(self) -> None:
        full = self._title_full
        if not full:
            self.title_label.setText("")
            return
        width = max(48, self.title_label.width() - 2)
        if self.title_label.width() <= 0:
            width = max(48, self.width() - 12, _CARD_WIDTH - 12)
        elided = self.title_label.fontMetrics().elidedText(
            full, Qt.TextElideMode.ElideMiddle, width
        )
        self.title_label.setText(elided)

    def set_selected(self, selected: bool) -> None:
        selected = bool(selected)
        if bool(self.property("selected")) == selected:
            return
        self.setProperty("selected", selected)
        repolish_widget(self)
        # The selected accent frame lives on the ThumbPreview surface; a parent
        # polish alone leaves the child's rule cached.
        repolish_widget(self.thumb_label)

    def _set_hovered(self, hovered: bool) -> None:
        """Drive the QSS :hover border without WA_Hover on the whole card.

        WA_Hover would restyle every child each time the pointer crosses the
        grid; the wrap Enter/Leave events give the same affordance for one card.
        """
        hovered = bool(hovered)
        if bool(self.property("hovered")) == hovered:
            return
        self.setProperty("hovered", hovered)
        repolish_widget(self)

    def _start_shimmer(self) -> None:
        # The visible thumb surface is the ThumbPreview label, not the wrap:
        # the label carries its own FIELD background and covers the wrap.
        self._shimmer_phase = False
        self.thumb_label.setProperty("shimmer", "a")
        repolish_widget(self.thumb_label)
        self._shimmer_timer.start()

    def _stop_shimmer(self) -> None:
        self._shimmer_timer.stop()
        if self.thumb_label.property("shimmer"):
            self.thumb_label.setProperty("shimmer", "")
            repolish_widget(self.thumb_label)

    def _toggle_shimmer(self) -> None:
        self._shimmer_phase = not self._shimmer_phase
        self.thumb_label.setProperty("shimmer", "b" if self._shimmer_phase else "a")
        repolish_widget(self.thumb_label)

    def _thumb_contains_cursor(self) -> bool:
        pos = self.thumb_wrap.mapFromGlobal(QCursor.pos())
        return self.thumb_wrap.rect().contains(pos)

    def _request_overlay(self, wanted: bool) -> None:
        if wanted:
            self._hide_timer.stop()
            if self._overlay_wanted:
                return
            # Wait until the pointer rests. Building buttons on every card the
            # mouse crosses stalls the grid.
            self._hover_timer.start()
            return
        self._hover_timer.stop()
        # Delay hide so moving onto buttons never collapses the overlay.
        self._hide_timer.start(_OVERLAY_HIDE_DELAY_MS)

    def _show_overlay_now(self) -> None:
        self._overlay_wanted = True
        # Defer QPushButton creation until the first hover so populate stays cheap.
        if not self._actions_ready and self._pending_action_texts is not None:
            self._rebuild_action_buttons(self._pending_action_texts)
            self._pending_action_texts = None
            self._fit_overlay_actions()
        self._layout_thumb_chrome()
        self.action_overlay.show()
        self.action_overlay.raise_()
        self.action_buttons.raise_()
        self.rank_label.raise_()

    def _hide_overlay_now(self) -> None:
        if self._thumb_contains_cursor():
            self._overlay_wanted = True
            return
        self._overlay_wanted = False
        self.action_overlay.hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._on_select is not None:
            self._on_select(self)
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._match_kind == "image"
            and self._video_path
            and self._on_preview is not None
        ):
            self._on_preview(self._video_path, self._preview_sec, self._end_sec)
        super().mousePressEvent(event)

    def _emit_preview(self) -> None:
        if self._on_select is not None:
            self._on_select(self)
        if self._video_path and self._on_preview:
            self._on_preview(self._video_path, self._preview_sec, self._end_sec)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._video_path and self._match_kind == "image":
            if self._on_select is not None:
                self._on_select(self)
            if self._on_export is not None:
                self._on_export(self._video_path, self._start_sec, self._end_sec)
            elif self._on_locate is not None:
                self._on_locate(self._video_path)
            super().mouseDoubleClickEvent(event)
            return
        if event.button() == Qt.MouseButton.LeftButton and self._video_path and self._on_preview:
            if self._on_select is not None:
                self._on_select(self)
            self._on_preview(self._video_path, self._preview_sec, self._end_sec)
        super().mouseDoubleClickEvent(event)

    def apply_slot(self, width: int, thumb_h: int) -> None:
        self.setFixedWidth(int(width))
        self.thumb_wrap.setFixedHeight(int(thumb_h))
        self.thumb_label.setMinimumHeight(int(thumb_h))
        self.thumb_label.setMaximumHeight(int(thumb_h))
        self._layout_thumb_chrome()
        self._fit_overlay_actions(int(width))
        self._refresh_title_elide()
        self._refresh_meta_elide()
        if self._source_pixmap is not None:
            self._paint_thumbnail(self._source_pixmap)

    def _refresh_meta_elide(self) -> None:
        full = str(getattr(self, "_meta_full", "") or self.meta_label.toolTip() or "")
        if not full:
            return
        width = self.meta_label.width()
        if width <= 0:
            badge_w = self.badge_label.sizeHint().width() + 8 if self.badge_label.isVisible() else 0
            width = max(48, self.width() - 20 - badge_w)
        else:
            width = max(48, width - 2)
        self.meta_label.setText(
            self.meta_label.fontMetrics().elidedText(full, Qt.TextElideMode.ElideRight, width)
        )

    def set_thumbnail(self, pixmap) -> None:
        if pixmap is None or (isinstance(pixmap, QPixmap) and pixmap.isNull()):
            self._stop_shimmer()
            self._source_pixmap = None
            self.thumb_label.setPixmap(QPixmap())
            self.thumb_label.setText("—")
            return
        self._stop_shimmer()
        self._source_pixmap = pixmap
        self._paint_thumbnail(pixmap)

    def _paint_thumbnail(self, pixmap) -> None:
        logical_w = max(160, self.thumb_label.width(), self.width() - 16)
        logical_h = max(90, self.thumb_label.height())
        scaled = fit_thumb_pixmap(pixmap, logical_w, logical_h)
        self.thumb_label.setText("")
        self.thumb_label.setPixmap(scaled)

    def _clear_action_buttons(self) -> None:
        for button in list(self._overlay_buttons):
            button.hide()
            button.setParent(None)
            button.deleteLater()
        self._overlay_buttons = []
        self.action_buttons.hide()

    def _place_action_button(self, button: QPushButton, index: int) -> None:
        del index
        self._overlay_buttons.append(button)

    def _fit_overlay_actions(self, card_width: int | None = None) -> None:
        """Icon actions in one row on the thumbnail's bottom-right."""
        buttons = [button for button in self._overlay_buttons if isValid(button)]
        self._overlay_buttons = buttons
        if not buttons:
            self.action_buttons.hide()
            return
        measure_w = max(1, int(card_width if card_width is not None else self.width()))
        place_w = self.action_overlay.width() if self.action_overlay.width() > 1 else measure_w
        place_h = self.action_overlay.height() if self.action_overlay.height() > 1 else self.thumb_wrap.height()
        gap = 4
        margin = 8
        side, icon = overlay_button_size(place_h if place_h > 1 else grid_metrics(RESULT_SCALE_DEFAULT)[2])
        for button in buttons:
            button.setParent(self.action_buttons)
            button.setIconSize(QSize(icon, icon))
        block_w = side * len(buttons) + gap * max(0, len(buttons) - 1)
        left = max(margin, place_w - block_w - margin)
        top = max(margin, place_h - side - margin)
        self.action_buttons.setGeometry(left, top, max(1, block_w), side)
        self.action_buttons.show()
        x = 0
        for button in buttons:
            button.setFixedSize(side, side)
            button.move(x, 0)
            button.show()
            x += side + gap

    def _hover_hint(self, texts: dict) -> str:
        if self._match_kind == "image":
            return _fallback_text(texts, "result_grid_hover_open", "双击打开", "Double-click to open")
        return _fallback_text(texts, "result_grid_hover_play", "双击播放", "Double-click to play")

    def _apply_hover_hint(self, texts: dict) -> None:
        hint = self._hover_hint(texts)
        self.setToolTip(hint)
        self.thumb_wrap.setToolTip(hint)
        self.action_overlay.setToolTip(hint)

    def _rebuild_action_buttons(self, texts: dict) -> None:
        self._clear_action_buttons()
        commands: list[tuple[str, str, str, object]] = []

        def add_command(key: str, label: str, tip: str, callback) -> None:
            commands.append((key, label, tip, callback))

        if self._match_kind == "image":
            add_command(
                "preview",
                _fallback_text(texts, "preview", "预览", "Preview"),
                _fallback_text(texts, "preview_tip", "", ""),
                self._emit_preview,
            )
            add_command(
                "locate",
                _fallback_text(texts, "locate", "定位", "Locate"),
                _fallback_text(texts, "locate_tip", "", ""),
                lambda: self._on_locate and self._on_locate(self._video_path),
            )
            add_command(
                "open",
                _fallback_text(texts, "gallery_open", "打开原图", "Open original"),
                "",
                lambda: self._on_export
                and self._on_export(self._video_path, self._start_sec, self._end_sec),
            )
        else:
            add_command(
                "preview",
                _fallback_text(texts, "preview", "预览", "Preview"),
                _fallback_text(texts, "preview_tip", "", ""),
                self._emit_preview,
            )
            if str(self._match_kind or "") == "video" and self._on_deep_locate is not None:
                add_command(
                    "track",
                    _fallback_text(texts, "result_track", "追踪", "Track"),
                    _fallback_text(texts, "deep_locate_tip", "", ""),
                    lambda: self._on_deep_locate
                    and self._on_deep_locate(self._video_path, self._start_sec, float(self._score)),
                )
            add_command(
                "locate",
                _fallback_text(texts, "locate", "定位", "Locate"),
                _fallback_text(texts, "locate_tip", "", ""),
                lambda: self._on_locate and self._on_locate(self._video_path),
            )
            add_command(
                "export",
                _fallback_text(texts, "export_clip", "导出", "Export"),
                _fallback_text(
                    texts, "export_clip_tip", "导出原画质片段", "Export original-quality clip"
                ),
                lambda: self._on_export
                and self._on_export(self._video_path, self._start_sec, self._end_sec),
            )
            if self._on_add_to_shot_list is not None:
                add_command(
                    "add",
                    _fallback_text(texts, "shot_list_add", "加入", "Add"),
                    _fallback_text(texts, "shot_list_add_tip", "加入素材篮", "Add to shot list"),
                    lambda: self._on_add_to_shot_list
                    and self._on_add_to_shot_list(
                        self._video_path,
                        self._start_sec,
                        self._end_sec,
                        float(self._score),
                        str(self._match_kind or "frame"),
                    ),
                )

        self._apply_hover_hint(texts)
        buttons = []
        for key, label, _tip, callback in commands:
            button = _overlay_action_button(_overlay_icon(key), label, key)
            button.clicked.connect(callback)
            buttons.append(button)

        self._overlay_buttons = []
        for index, button in enumerate(buttons):
            self._place_action_button(button, index)
        self._actions_ready = True
        self._fit_overlay_actions()

    def bind(
        self,
        *,
        rank: int,
        hit,
        texts: dict,
        on_preview,
        on_locate=None,
        on_export=None,
        on_deep_locate=None,
        on_add_to_shot_list=None,
        clip_score_mode: bool = False,
        low_confidence: bool = False,
        loading_text: str = "…",
    ) -> None:
        coerced = coerce_search_hit(hit)
        self._video_path = str(coerced.video_path or "")
        self._start_sec = float(coerced.start_sec)
        self._end_sec = float(coerced.end_sec)
        peak = getattr(coerced, "peak_sec", None)
        self._preview_sec = float(peak) if peak is not None else self._start_sec
        self._score = float(coerced.score)
        self._match_kind = str(getattr(coerced, "match_kind", "frame") or "frame")
        matched_text = str(getattr(coerced, "matched_text", "") or "").strip()

        self._on_preview = on_preview
        self._on_locate = on_locate
        self._on_export = on_export
        self._on_deep_locate = on_deep_locate
        self._on_add_to_shot_list = on_add_to_shot_list

        self._fit_rank_label(rank)
        # Drop the previous hit's frame before apply_slot. Otherwise a recycled
        # card paints that pixmap back and fast scrolling never replaces it.
        self._source_pixmap = None
        self.thumb_label.setPixmap(QPixmap())
        self.thumb_label.setText(loading_text)
        self._start_shimmer()

        base_name = video_display_name(self._video_path)
        if self._match_kind in {"dialogue", "tags"} and matched_text:
            self._set_title_text(matched_text, f"{readable_media_location(self._video_path)}\n\n{matched_text}")
        else:
            self._set_title_text(base_name, readable_media_location(self._video_path))

        time_text = ""
        if self._match_kind != "image":
            time_text = _format_time_range(
                self._start_sec, self._end_sec, texts, match_kind=self._match_kind
            )
        if clip_score_mode:
            pct = format_clip_score_percent(self._score)
            tier = resolve_clip_confidence_label(self._score, texts)
            score_text = f"{pct} · {tier}" if tier else pct
        else:
            score_text = f"{int(self._score * 100)}%"
        if low_confidence:
            score_text = f"{score_text} ⚠"
        badge = ""
        self._group_id = None
        if bool(getattr(coerced, "show_badge", False)):
            badge = group_badge_text(coerced, texts)
            raw_group = getattr(coerced, "group_id", None)
            self._group_id = None if raw_group is None else int(raw_group)
            if self._group_id is None or self._group_id < 0:
                self._group_id = None
                badge = ""
        meta = score_text if self._match_kind == "image" or not time_text else f"{time_text} · {score_text}"
        subtitle = group_subtitle_text(coerced, texts) if badge else ""
        self._meta_full = meta
        self.meta_label.setToolTip(meta)
        if badge:
            self.badge_label.setText(badge)
            self.badge_label.setToolTip(subtitle or badge)
            self.badge_label.show()
            self.meta_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        else:
            self.badge_label.clear()
            self.badge_label.setToolTip("")
            self.badge_label.hide()
            self.meta_label.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        self._refresh_meta_elide()

        # Build overlay buttons lazily on first hover (table virtualization companion).
        self._clear_action_buttons()
        self._overlay_buttons = []
        self._actions_ready = False
        self._pending_action_texts = dict(texts or {})
        self._apply_hover_hint(self._pending_action_texts)
        self._hide_timer.stop()
        self._hover_timer.stop()
        self._overlay_wanted = False
        self.action_overlay.hide()
        self.set_selected(False)
        self._set_hovered(False)
        self.updateGeometry()


class ResultGrid(QScrollArea):
    """Wrapping card grid for local search hits (viewport card pool / recycle)."""

    group_open_requested = Signal(int)

    _ROW_BUFFER = 2
    # First search used to build the pool on the hot path (~300ms). Warm a
    # handful of hidden cards after the first paint instead.
    _POOL_PREWARM = 10
    # Screens of decoded thumbnails to keep around the visible window.
    # Pixmaps are refillable from the bounded LRU thumb cache, so rows far
    # outside the window must not pin memory for the whole session.
    _PIXMAP_RETAIN_SCREENS = 2

    def __init__(self, parent=None, *, min_height: int | None = None):
        super().__init__(parent)
        # setWidget() installs this object as an event filter before the rest of init.
        self._pool_prewarm_done = False
        self.setObjectName("ResultGrid")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        if min_height is not None:
            self.setMinimumHeight(min_height)

        self._host = QWidget()
        self._host.setObjectName("ResultGridHost")
        self._host.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        # Absolute card geometry (not QGridLayout rows) so off-screen logical rows
        # still reserve scroll height without creating widgets.
        self._grid = QGridLayout(self._host)
        self._grid.setContentsMargins(8, 8, 8, _GRID_BOTTOM_PAD)
        self._grid.setHorizontalSpacing(_CARD_SPACING)
        self._grid.setVerticalSpacing(_CARD_SPACING)
        self._grid.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.setWidget(self._host)

        # Authoritative hit list. Each entry holds bind kwargs + optional pixmap.
        self._items: list[dict] = []
        # Recycled ResultGridCard pool (≈ visible rows × cols, not len(items)).
        self._cards: list[ResultGridCard] = []
        self._bound: dict[int, ResultGridCard] = {}
        self._selected_index: int | None = None
        self._selected: ResultGridCard | None = None
        self._cols = 1
        self._side_pad = 8
        self._card_w = _CARD_WIDTH
        self._thumb_h = _THUMB_HEIGHT
        self._row_pitch = 0
        self._scale_percent = RESULT_SCALE_DEFAULT
        self._syncing = False
        self._pending_restore: tuple[int, int | None] | None = None
        self._visible_span: tuple[int, int] | None = None

        self.verticalScrollBar().valueChanged.connect(self._on_scroll)

    def set_display_scale(self, scale_percent: int) -> None:
        """Resize every card. Existing thumbnails are refit from the source frame."""
        self._scale_percent = clamp_result_scale_percent(scale_percent)
        self._reflow(force=True)

    def _card_slot_width(self) -> int:
        card_w, _card_min, _thumb_h = grid_metrics(self._scale_percent)
        return card_w

    def count(self) -> int:
        return len(self._items)

    def clear(self) -> None:
        self._items = []
        self._bound.clear()
        self._visible_span = None
        self._selected_index = None
        self._selected = None
        for card in self._cards:
            if not isValid(card):
                continue
            card._logical_index = None
            card.set_selected(False)
            card.hide()
            self._grid.removeWidget(card)
        self._host.setMinimumHeight(0)

    def set_thumbnail(self, row: int, pixmap) -> None:
        if row < 0 or row >= len(self._items):
            return
        # Own a copy so callers can drop their temporary QPixmap.
        if pixmap is not None and not (isinstance(pixmap, QPixmap) and pixmap.isNull()):
            pixmap = QPixmap(pixmap)
        self._items[row]["pixmap"] = pixmap
        card = self._bound.get(row)
        if card is not None and isValid(card):
            card.set_thumbnail(pixmap)

    def populate(
        self,
        results,
        on_preview,
        on_locate,
        on_export,
        texts,
        on_deep_locate=None,
        on_add_to_shot_list=None,
        *,
        clip_score_mode: bool = False,
        low_confidence_score: float | None = None,
        rank_offset: int = 0,
        highlight_query: str = "",
        dialogue_match_mode: str = "",
    ) -> None:
        del highlight_query, dialogue_match_mode
        self._pending_restore = None
        self.clear()
        self._extend_items(
            results,
            on_preview,
            on_locate,
            on_export,
            texts,
            on_deep_locate=on_deep_locate,
            on_add_to_shot_list=on_add_to_shot_list,
            clip_score_mode=clip_score_mode,
            low_confidence_score=low_confidence_score,
            rank_offset=rank_offset,
        )
        self._selected_index = None
        self._selected = None
        self._reflow(force=True)
        QTimer.singleShot(0, self._after_layout)

    def append(
        self,
        results,
        on_preview,
        on_locate,
        on_export,
        texts,
        on_deep_locate=None,
        on_add_to_shot_list=None,
        *,
        clip_score_mode: bool = False,
        low_confidence_score: float | None = None,
        rank_offset: int = 0,
        highlight_query: str = "",
        dialogue_match_mode: str = "",
    ) -> None:
        """Add hits under the current list without moving the scroll position."""
        del highlight_query, dialogue_match_mode
        rows = list(results or [])
        if not rows:
            return
        bar = self.verticalScrollBar()
        scroll_pos = int(bar.value())
        self._extend_items(
            rows,
            on_preview,
            on_locate,
            on_export,
            texts,
            on_deep_locate=on_deep_locate,
            on_add_to_shot_list=on_add_to_shot_list,
            clip_score_mode=clip_score_mode,
            low_confidence_score=low_confidence_score,
            rank_offset=rank_offset,
        )
        self._reflow(force=True)
        bar.setValue(scroll_pos)
        QTimer.singleShot(0, lambda: self._restore_scroll(scroll_pos))

    def _extend_items(
        self,
        results,
        on_preview,
        on_locate,
        on_export,
        texts,
        *,
        on_deep_locate=None,
        on_add_to_shot_list=None,
        clip_score_mode: bool = False,
        low_confidence_score: float | None = None,
        rank_offset: int = 0,
    ) -> None:
        loading = (texts or {}).get("thumb_loading", "…")
        for index, raw in enumerate(results or []):
            low_confidence = (
                low_confidence_score is not None
                and rank_offset + index == 0
                and float(coerce_search_hit(raw).score) < float(low_confidence_score)
            )
            rank = int(getattr(raw, "display_rank", 0) or 0) or (rank_offset + index + 1)
            self._items.append(
                {
                    "hit": raw,
                    "rank": rank,
                    "texts": texts,
                    "on_preview": on_preview,
                    "on_locate": on_locate,
                    "on_export": on_export,
                    "on_deep_locate": on_deep_locate,
                    "on_add_to_shot_list": on_add_to_shot_list,
                    "clip_score_mode": clip_score_mode,
                    "low_confidence": low_confidence,
                    "loading_text": loading,
                    "pixmap": None,
                }
            )

    def _emit_open_group(self, group_id: int) -> None:
        self.group_open_requested.emit(int(group_id))

    def _select_card(self, card: ResultGridCard) -> None:
        idx = getattr(card, "_logical_index", None)
        self._selected_index = idx if isinstance(idx, int) else None
        self._selected = card if self._selected_index is not None else None
        for other in self._cards:
            if not isValid(other):
                continue
            other.set_selected(getattr(other, "_logical_index", None) == self._selected_index)

    def select_match(self, video_path: str, start_sec: float) -> bool:
        """Mark the hit that is playing and scroll it into the grid."""
        target = str(video_path or "").strip().replace("/", "\\").lower()
        best_index = None
        best_delta = 0.51
        for index, item in enumerate(self._items):
            coerced = coerce_search_hit(item["hit"])
            card_path = str(coerced.video_path or "").strip().replace("/", "\\").lower()
            if card_path != target:
                continue
            delta = abs(float(coerced.start_sec) - float(start_sec or 0.0))
            if delta < best_delta:
                best_index = index
                best_delta = delta
        if best_index is None:
            return False
        self._selected_index = best_index
        self._ensure_index_visible(best_index)
        self._sync_visible(force_rebind=False)
        card = self._bound.get(best_index)
        if card is not None and isValid(card):
            self._selected = card
            for other in self._cards:
                if isValid(other):
                    other.set_selected(getattr(other, "_logical_index", None) == best_index)
            self.ensureWidgetVisible(card, 24, 24)
        return True

    def card_at(self, logical_index: int) -> ResultGridCard | None:
        """Return the live pool card currently bound to a logical hit, if any."""
        card = self._bound.get(int(logical_index))
        if card is not None and isValid(card):
            return card
        return None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.isVisible():
            return
        timer = getattr(self, "_reflow_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(40)
            timer.timeout.connect(lambda: self._reflow())
            self._reflow_timer = timer
        timer.start()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self._reflow()

    def eventFilter(self, watched, event):  # noqa: N802
        # QScrollArea already filters its viewport. Hook that path; do not remove the filter.
        if not self._pool_prewarm_done and event.type() == QEvent.Type.Paint:
            viewport = self.viewport()
            if viewport is not None and viewport.width() >= 40 and viewport.height() >= 40:
                self._pool_prewarm_done = True
                # After this paint returns, so the first frame is not waiting on the pool.
                QTimer.singleShot(0, self._prewarm_pool)
        return super().eventFilter(watched, event)

    def _prewarm_pool(self) -> None:
        """Build a few hidden cards so the first populate does not construct them."""
        if not isValid(self) or not isValid(self._host):
            return
        self._ensure_pool(self._POOL_PREWARM)
        for card in self._cards:
            if not isValid(card):
                continue
            card.ensurePolished()
            for child in card.findChildren(QWidget):
                if isValid(child):
                    child.ensurePolished()

    def _on_scroll(self, _value: int = 0) -> None:
        if self._syncing:
            return
        self._sync_visible()

    def _after_layout(self) -> None:
        self._sync_host_height()
        self._sync_visible(force_rebind=True)
        pending = self._pending_restore
        self._pending_restore = None
        if pending:
            scroll, index = pending
            # Scroll range settles after this layout. Restore on the next turn.
            QTimer.singleShot(0, lambda s=int(scroll), i=index: self.restore_viewport(s, i))

    def restore_viewport(self, scroll_value: int, selected_index: int | None = None) -> None:
        """Put the list back where it was, and mark the card the user opened."""
        index = None
        if selected_index is not None and 0 <= int(selected_index) < len(self._items):
            index = int(selected_index)
            self._selected_index = index
        self._restore_scroll(max(0, int(scroll_value)))
        if index is None:
            return
        self._ensure_index_visible(index)
        self._sync_visible()
        for card in self._cards:
            if isValid(card):
                card.set_selected(getattr(card, "_logical_index", None) == index)

    def _restore_scroll(self, scroll_pos: int) -> None:
        self._sync_host_height()
        self.verticalScrollBar().setValue(int(scroll_pos))
        self._sync_visible(force_rebind=True)

    def _reflow(self, *, force: bool = False) -> None:
        width = max(1, self.viewport().width())
        cols, card_w, thumb_h = grid_column_plan(width, self._scale_percent)
        used = cols * card_w + max(0, cols - 1) * _CARD_SPACING
        side = max(8, (width - used) // 2)
        geometry_changed = (
            force
            or cols != self._cols
            or side != self._side_pad
            or card_w != self._card_w
            or thumb_h != self._thumb_h
        )
        self._cols = cols
        self._side_pad = side
        self._card_w = card_w
        self._thumb_h = thumb_h
        self._grid.setContentsMargins(side, 8, side, _GRID_BOTTOM_PAD)
        # Measure row pitch from one pool card (or a throwaway) after apply_slot.
        probe = self._cards[0] if self._cards and isValid(self._cards[0]) else None
        if probe is None:
            probe = ResultGridCard(self._host)
            probe.hide()
            self._cards.append(probe)
            probe._on_select = self._select_card
        probe.apply_slot(card_w, thumb_h)
        card_h = max(
            int(probe.sizeHint().height()),
            int(probe.minimumSizeHint().height()),
            int(thumb_h) + 48,
        )
        self._row_pitch = card_h + _CARD_SPACING
        for card in self._cards:
            if isValid(card):
                card.apply_slot(card_w, thumb_h)
        self._sync_host_height()
        self._sync_visible(force_rebind=geometry_changed)

    def _logical_rows(self) -> int:
        cols = max(1, int(self._cols))
        n = len(self._items)
        if n <= 0:
            return 0
        return (n + cols - 1) // cols

    def _sync_host_height(self) -> None:
        """Host height = full logical grid so the scrollbar range stays correct."""
        if not isValid(self) or not isValid(self._host):
            return
        if not self._items:
            self._host.setMinimumHeight(0)
            return
        margins = self._grid.contentsMargins()
        rows = self._logical_rows()
        pitch = self._row_pitch_px()
        # pitch includes inter-row spacing; last row has no trailing gap below cards
        # but bottom margin still applies.
        body = rows * pitch - _CARD_SPACING if rows > 0 else 0
        total = int(margins.top()) + int(margins.bottom()) + max(0, body) + 8
        if self._host.minimumHeight() != total:
            self._host.setMinimumHeight(total)
            self._host.updateGeometry()

    def _row_pitch_px(self) -> int:
        """Never use a 1px pitch — that would treat the whole list as "visible"."""
        measured = int(self._row_pitch or 0)
        floor = int(self._thumb_h or _THUMB_HEIGHT) + 48 + _CARD_SPACING
        return max(measured, floor, 120)

    def _visible_index_range(self) -> tuple[int, int]:
        n = len(self._items)
        if n <= 0:
            return 0, -1
        cols = max(1, int(self._cols))
        pitch = self._row_pitch_px()
        margins = self._grid.contentsMargins()
        top_margin = int(margins.top())
        scroll = int(self.verticalScrollBar().value())
        view_h = max(1, int(self.viewport().height()))
        first_row = max(0, (scroll - top_margin) // pitch - self._ROW_BUFFER)
        last_row = ((scroll + view_h - top_margin) // pitch) + self._ROW_BUFFER
        max_row = self._logical_rows() - 1
        first_row = max(0, min(first_row, max_row))
        last_row = max(0, min(last_row, max_row))
        first = first_row * cols
        last = min(n - 1, (last_row + 1) * cols - 1)
        return first, last

    def _ensure_pool(self, need: int) -> None:
        # Cap growth so a bad pitch cannot spawn one widget per hit.
        cols = max(1, int(self._cols))
        view_h = max(1, int(self.viewport().height()))
        pitch = self._row_pitch_px()
        view_rows = max(1, (view_h + pitch - 1) // pitch)
        soft_cap = cols * (view_rows + self._ROW_BUFFER * 2 + 2)
        need = max(0, min(int(need), soft_cap, 64))
        while len(self._cards) < need:
            if not isValid(self._host):
                break
            card = ResultGridCard(self._host)
            card.hide()
            card._on_select = self._select_card
            card._logical_index = None
            self._cards.append(card)
        # Drop invalid entries (deleteLater leftovers).
        self._cards = [c for c in self._cards if isValid(c)]

    def _evict_offscreen_pixmaps(self, first: int, last: int) -> None:
        """Drop decoded thumbnails far outside the visible window.

        Scrolling back refills from the bounded LRU thumb cache via the
        controller's visible-thumbnail pass, so retaining every pixmap the
        user ever scrolled past would pin ~40 KB per hit for the session.
        """
        items = self._items
        n = len(items)
        if n == 0:
            return
        window = max(1, int(last) - int(first) + 1)
        margin = window * self._PIXMAP_RETAIN_SCREENS
        keep_lo = max(0, int(first) - margin)
        keep_hi = min(n - 1, int(last) + margin)
        for i in range(n):
            if keep_lo <= i <= keep_hi:
                continue
            item = items[i]
            if item.get("pixmap") is not None:
                item["pixmap"] = None

    def _unbind_card(self, card: ResultGridCard) -> None:
        idx = getattr(card, "_logical_index", None)
        if isinstance(idx, int) and self._bound.get(idx) is card:
            self._bound.pop(idx, None)
        card._logical_index = None
        card._stop_shimmer()
        card.hide()
        self._grid.removeWidget(card)

    def _bind_card(self, card: ResultGridCard, index: int) -> None:
        item = self._items[index]
        card.bind(
            rank=int(item["rank"]),
            hit=item["hit"],
            texts=item["texts"],
            on_preview=item["on_preview"],
            on_locate=item["on_locate"],
            on_export=item["on_export"],
            on_deep_locate=item["on_deep_locate"],
            on_add_to_shot_list=item["on_add_to_shot_list"],
            clip_score_mode=bool(item["clip_score_mode"]),
            low_confidence=bool(item["low_confidence"]),
            loading_text=str(item["loading_text"]),
        )
        card._on_select = self._select_card
        card._on_open_group = self._emit_open_group
        card._logical_index = index
        card.apply_slot(self._card_w, self._thumb_h)
        pix = item.get("pixmap")
        if pix is not None:
            card.set_thumbnail(pix)
        card.set_selected(index == self._selected_index)
        self._bound[index] = card
        self._place_card(card, index)
        card.show()

    def _place_card(self, card: ResultGridCard, index: int) -> None:
        cols = max(1, int(self._cols))
        row, col = divmod(int(index), cols)
        margins = self._grid.contentsMargins()
        x = int(margins.left()) + col * (self._card_w + _CARD_SPACING)
        y = int(margins.top()) + row * max(1, int(self._row_pitch))
        # Prefer absolute geometry so empty logical rows still scroll correctly.
        card.setFixedWidth(int(self._card_w))
        card_h = max(
            int(card.sizeHint().height()),
            int(card.minimumSizeHint().height()),
            int(self._thumb_h) + 48,
            max(0, int(self._row_pitch) - _CARD_SPACING),
        )
        card.setGeometry(x, y, int(self._card_w), card_h)
        card.raise_()
        # Not managed by QGridLayout — geometry is absolute on the host.
        self._grid.removeWidget(card)

    def _ensure_index_visible(self, index: int) -> None:
        cols = max(1, int(self._cols))
        pitch = self._row_pitch_px()
        margins = self._grid.contentsMargins()
        row = int(index) // cols
        y = int(margins.top()) + row * pitch
        bar = self.verticalScrollBar()
        view_h = max(1, int(self.viewport().height()))
        value = int(bar.value())
        if y < value:
            bar.setValue(y)
        elif y + pitch > value + view_h:
            bar.setValue(max(0, y + pitch - view_h))

    def _sync_visible(self, *, force_rebind: bool = False) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            if not self._items:
                for card in self._cards:
                    if isValid(card):
                        self._unbind_card(card)
                self._bound.clear()
                self._visible_span = None
                return
            first, last = self._visible_index_range()
            if last < first:
                for card in self._cards:
                    if isValid(card):
                        self._unbind_card(card)
                self._bound.clear()
                self._visible_span = None
                return
            span = (first, last)
            # Absolute card y is independent of the scrollbar. Pixel-scrolling
            # inside the same index window must not move or rebind widgets.
            if not force_rebind and span == self._visible_span:
                return
            self._visible_span = span
            self._evict_offscreen_pixmaps(first, last)
            need = last - first + 1
            self._ensure_pool(need)

            # Release cards whose logical index left the window.
            for idx in list(self._bound.keys()):
                if idx < first or idx > last:
                    card = self._bound.pop(idx)
                    if isValid(card):
                        self._unbind_card(card)

            free: list[ResultGridCard] = []
            for card in self._cards:
                if not isValid(card):
                    continue
                idx = getattr(card, "_logical_index", None)
                if idx is None:
                    free.append(card)
                elif force_rebind and first <= idx <= last:
                    # Geometry/scale changed: reposition; rebinding same hit is wasteful
                    # unless we force a full data refresh.
                    self._place_card(card, idx)
                    card.apply_slot(self._card_w, self._thumb_h)
                    card.set_selected(idx == self._selected_index)
                    card.show()

            for idx in range(first, last + 1):
                if idx in self._bound and isValid(self._bound[idx]):
                    card = self._bound[idx]
                    if force_rebind:
                        self._place_card(card, idx)
                    card.show()
                    continue
                if not free:
                    self._ensure_pool(len(self._cards) + 1)
                    free = [
                        c
                        for c in self._cards
                        if isValid(c) and getattr(c, "_logical_index", None) is None
                    ]
                if not free:
                    break
                card = free.pop()
                self._bind_card(card, idx)

            if self._selected_index is not None:
                bound = self._bound.get(self._selected_index)
                self._selected = bound if bound is not None and isValid(bound) else None
        finally:
            self._syncing = False

    def sizeHint(self) -> QSize:
        return QSize(480, 280)
