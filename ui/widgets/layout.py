from PySide6.QtCore import QSize
from PySide6.QtGui import QGuiApplication


WINDOW_SIZES = {
    "main": {
        # 1400 was search-over-results. The preview is an added right column.
        # 1100×680 is the roomy floor. Shorter desktops clamp to the screen, and the
        # shell (sidebar, results toolbar, preview column) shrinks with that height.
        "preferred": QSize(2040, 850),
        "minimum": QSize(1100, 680),
        "screen_margin": 72,
    },
    "about_dialog": {
        "preferred": QSize(620, 700),
        "minimum": QSize(520, 560),
        "screen_margin": 96,
    },
    "notice_dialog": {
        "preferred": QSize(620, 500),
        "minimum": QSize(560, 420),
        "screen_margin": 96,
    },
    "understanding_services_dialog": {
        "preferred": QSize(920, 640),
        "minimum": QSize(780, 520),
        "screen_margin": 72,
    },
    "recap_beats_dialog": {
        "preferred": QSize(1280, 820),
        "minimum": QSize(1040, 680),
        "screen_margin": 72,
    },
    "donate_dialog": {
        "preferred": QSize(520, 720),
        "minimum": QSize(460, 640),
        "screen_margin": 96,
    },
    "message_dialog": {
        "minimum_width": 440,
        "screen_margin": 96,
    },
}

COMPONENT_SIZES = {
    # One gutter between cards (and the page header, which is the same chrome).
    "card_gap": 16,
    "sidebar_width": 248,
    "nav_button_height": 44,
    "nav_button_height_floor": 30,
    "sidebar_action_height": 32,
    "sidebar_action_height_floor": 28,
    "sidebar_spacing": 8,
    "sidebar_spacing_floor": 4,
    "results_size_slider_width": 112,
    "results_size_slider_width_floor": 64,
    "results_column_min_width": 360,
    "results_column_min_width_floor": 220,
    "preview_column_min_width": 320,
    "preview_column_min_width_floor": 200,
    "image_drop_min_height": 160,
    # High-DPI / short logical windows: compress drop zone before crushing option rows.
    "image_drop_min_height_floor": 100,
    "search_query_tab_chrome_height": 41,
    "search_query_tab_page_margins_v": 8,
    # Must fit #SearchModeSelect (1px border + padding + text); too short clips the bottom edge.
    "search_image_options_row_height": 36,
    "preview_host_min_height": 240,
    "search_compare_baseline_height": 470,
    "search_panel_width_extra": 28,
    "compose_image_strip_height": 72,
    "link_query_preview_min_height": 210,
    "result_table_min_height": 420,
    "result_table_min_height_floor": 180,
    "compare_row_min_height_floor": 240,
    # Tall screens: do not lock the compare row to its preferred height, or results stay short.
    "compare_row_min_height_cap": 320,
    "preview_host_min_height_floor": 160,
    "video_scope_tree_min_height": 200,
    "progress_bar_height": 18,
    "progress_bar_min_width": 260,
    "settings_input_width": 116,
    # Choice combos. Numbers stay on settings_input_width; paths stay flexible.
    "field_width_md": 240,
    # One height for text buttons and one for form fields. Icon, nav, and
    # search-toolbar controls keep their own sizes.
    "text_button_height": 34,
    "form_field_height": 32,
    "search_option_combo_width": 96,
    "search_scope_select_width": 92,
    "mobile_bridge_qr_width": 56,
    # Soft floor for panel width math only; labels size to text (see SearchPanel.relayout_inline_fields).
    "search_field_label_width": 96,
    "search_field_gap": 4,
    "search_controls_group_gap": 8,
    "search_panel_card_margin": 8,
    "search_panel_card_margin_v": 4,
    "search_panel_block_gap": 4,
    "search_panel_open_height": 100,
    "search_panel_row_spacing": 8,
    "settings_path_input_width": 160,
    "understanding_form_label_width": 132,
}


def _coerce_sizes(config=None) -> dict:
    sizes = dict(COMPONENT_SIZES)
    if isinstance(config, dict):
        sizes.update(config)
    return sizes


# One height ladder. Drop zone uses the short rungs; panes use the tall rungs.
# Do not copy these numbers into call sites — change the tuple.
_HEIGHT_RUNGS_SHORT = (820, 720, 620)
_HEIGHT_RUNGS_TALL = (900, 800, 700)
_PAGE_CHROME_PX = 120


def image_drop_min_height(config=None, *, viewport_height: int | None = None) -> int:
    """Drop-zone floor; shrinks on short logical windows (125%/150% DPI)."""
    sizes = _coerce_sizes(config)
    preferred = int(sizes["image_drop_min_height"])
    floor = int(sizes.get("image_drop_min_height_floor", 100))
    available = int(viewport_height) if viewport_height is not None else _available_height()
    tall, mid, short = _HEIGHT_RUNGS_SHORT
    if available is None:
        return preferred
    if available >= tall:
        return preferred
    if available >= mid:
        return max(floor, min(preferred, 130))
    if available >= short:
        return max(floor, min(preferred, 110))
    return floor


def compute_search_query_tabs_height(config=None, *, viewport_height: int | None = None) -> int:
    sizes = _coerce_sizes(config)
    body = image_drop_min_height(sizes, viewport_height=viewport_height) + int(
        sizes.get("search_query_tab_page_margins_v", 12)
    )
    chrome = int(sizes.get("search_query_tab_chrome_height", 41))
    return body + chrome


def compare_row_card_height(config=None) -> int:
    """Preferred height for search/preview cards (sizeHint / first-run defaults)."""
    sizes = _coerce_sizes(config)
    return int(sizes["search_compare_baseline_height"]) + 22


def compute_search_panel_width(config=None) -> int:
    sizes = _coerce_sizes(config)
    label = int(sizes.get("search_field_label_width", 96))
    scope = int(sizes.get("search_scope_select_width", 104))
    qr = int(sizes.get("mobile_bridge_qr_width", 56))
    toggle = 52
    field_gap = int(sizes.get("search_field_gap", 4))
    group_gap = int(sizes.get("search_controls_group_gap", 12))
    card_margin = int(sizes.get("search_panel_card_margin", 12)) * 2
    cluster = label + field_gap + scope
    row1 = cluster + group_gap + label + field_gap + toggle + field_gap + qr
    row2 = cluster + group_gap + label + field_gap + toggle + field_gap + qr
    extra = int(sizes.get("search_panel_width_extra", 0))
    return max(row1, row2) + card_margin + extra


def _available_size(margin):
    app = QGuiApplication.instance()
    screen = app.primaryScreen() if app else None
    if not screen:
        return None

    geometry = screen.availableGeometry()
    width = max(320, geometry.width() - margin)
    height = max(240, geometry.height() - margin)
    return QSize(width, height)


def _available_height(margin=None) -> int | None:
    if margin is None:
        margin = WINDOW_SIZES["main"]["screen_margin"]
    available = _available_size(margin)
    return int(available.height()) if available is not None else None


def layout_viewport_height(window=None, *, margin=None) -> int | None:
    """Prefer the live window height; fall back to screen available height.

    Screen-only budgets are too optimistic under 125%/150% DPI: the window is
    often much shorter than ``availableGeometry`` in logical pixels.
    """
    try:
        if window is not None:
            height = int(window.height() or 0)
            if height >= 240:
                return height
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "ui/widgets/layout.py:176")
        pass
    return _available_height(margin)


def search_panel_chrome_height(config=None) -> int:
    """Fixed query-card chrome outside the tab body (model/options/actions/gaps)."""
    sizes = _coerce_sizes(config)
    card = int(sizes.get("search_panel_card_margin", 8)) * 2
    gap = max(6, int(sizes.get("search_panel_row_spacing", 4)))
    model = 20
    options = int(sizes.get("search_image_options_row_height", 36))
    action = 36
    slack = 16  # combo bottom border + DPI rounding
    # model + tabs + mobile + mode + actions → 4 gaps between 5 blocks (tabs counted elsewhere)
    return card + model + options + options + action + (gap * 4) + slack


def search_panel_min_height(config=None, *, viewport_height: int | None = None) -> int:
    """Hard floor for the query card so option rows never crush into each other.

    Tab/drop body shrinks with ``viewport_height``; option rows stay fixed.
    """
    sizes = _coerce_sizes(config)
    tabs = compute_search_query_tabs_height(sizes, viewport_height=viewport_height)
    return search_panel_chrome_height(sizes) + tabs


def compare_row_idle_min_height(config=None, *, viewport_height: int | None = None) -> int:
    """Alias for the query-card floor (kept for older call sites / tests)."""
    return search_panel_min_height(config, viewport_height=viewport_height)


def compare_row_min_height(config=None, *, viewport_height: int | None = None) -> int:
    """Hard minimum for the compare row; always reserves space for the results table.

    Preferred card height is only a sizeHint / first-run default. Using it as the
    hard minimum on tall screens locked the top pane and starved the results table.
    """
    sizes = _coerce_sizes(config)
    preferred = compare_row_card_height(sizes)
    panel_floor = search_panel_min_height(sizes, viewport_height=viewport_height)
    floor = max(int(sizes.get("compare_row_min_height_floor", 240)), panel_floor)
    soft_cap = max(int(sizes.get("compare_row_min_height_cap", 320)), floor)
    results_floor = int(sizes.get("result_table_min_height_floor", 180))
    # Page chrome under the workspace splitter (header / margins / handle).
    chrome = _PAGE_CHROME_PX
    available = int(viewport_height) if viewport_height is not None else _available_height()
    if available is None:
        return min(max(preferred, floor), soft_cap)
    # Results keep a floor first; top row takes whatever remains (capped).
    top_budget = max(floor, int(available) - chrome - results_floor)
    capped = min(max(preferred, floor), soft_cap, top_budget)
    _tall, mid, short = _HEIGHT_RUNGS_TALL
    if available >= mid:
        return capped
    if available >= short:
        return min(capped, max(floor, 300))
    return floor


def result_table_min_height(config=None, *, viewport_height: int | None = None) -> int:
    """Hard minimum for the search results table; shrinks on short screens."""
    sizes = _coerce_sizes(config)
    preferred = int(sizes["result_table_min_height"])
    floor = int(sizes.get("result_table_min_height_floor", 180))
    available = int(viewport_height) if viewport_height is not None else _available_height()
    tall, mid, short = _HEIGHT_RUNGS_TALL
    if available is None:
        return min(preferred, 240)
    if available >= tall:
        return preferred
    if available >= mid:
        return min(preferred, 280)
    if available >= short:
        return min(preferred, 220)
    return min(preferred, floor)


def preview_host_min_height(config=None, *, viewport_height: int | None = None) -> int:
    """Minimum preview surface height inside the compare row."""
    sizes = _coerce_sizes(config)
    preferred = int(sizes["preview_host_min_height"])
    floor = int(sizes.get("preview_host_min_height_floor", 180))
    available = int(viewport_height) if viewport_height is not None else _available_height()
    tall, mid, short = _HEIGHT_RUNGS_TALL
    if available is None:
        return min(preferred, 220)
    if available >= tall:
        return preferred
    if available >= mid:
        return min(preferred, 240)
    if available >= short:
        return min(preferred, 200)
    return min(preferred, floor)


def clamp_size(preferred, margin):
    available = _available_size(margin)
    if not available:
        return QSize(preferred)
    return QSize(min(preferred.width(), available.width()), min(preferred.height(), available.height()))


def apply_window_size(window, preferred, minimum, margin):
    """Open at the preferred size. The floor holds only when the screen can show it.

    A shorter desktop keeps the window inside the work area. Inner chrome then
    shrinks with the real size instead of staying at a fixed pixel size.
    """
    target = clamp_size(preferred, margin)
    available = _available_size(margin)
    min_width = max(1, int(minimum.width()))
    min_height = max(1, int(minimum.height()))
    if available is not None:
        min_width = min(min_width, int(available.width()))
        min_height = min(min_height, int(available.height()))
    min_width = min(min_width, int(target.width()))
    min_height = min(min_height, int(target.height()))
    window.setMinimumSize(min_width, min_height)
    window.resize(target)


def apply_dialog_size(dialog, preferred, minimum, margin):
    target = clamp_size(preferred, margin)
    available = _available_size(margin)
    min_width = min(minimum.width(), target.width())
    min_height = min(minimum.height(), target.height())
    if available is not None:
        min_width = min(min_width, max(320, int(available.width() * 0.95)))
        min_height = min(min_height, max(240, int(available.height() * 0.95)))
    dialog.setMinimumSize(min_width, min_height)
    dialog.resize(target)


def message_dialog_min_width(default_width, margin):
    available = _available_size(margin)
    if not available:
        return default_width
    return min(default_width, available.width())


def fit_splitter_pair(
    total: int,
    saved_a: int,
    saved_b: int,
    *,
    a_min: int,
    b_min: int,
    default_a: int,
    default_b: int,
    drift_ratio: float = 0.25,
) -> list[int]:
    """Scale or discard a saved splitter pair so both sides respect mins on the current viewport."""
    total = max(0, int(total or 0))
    a_min = max(1, int(a_min))
    b_min = max(1, int(b_min))
    default_a = max(a_min, int(default_a))
    default_b = max(b_min, int(default_b))

    def _defaults() -> list[int]:
        if total <= 0:
            return [default_a, default_b]
        need = a_min + b_min
        if total < need:
            if total <= a_min:
                return [max(1, total // 2), max(1, total - total // 2)]
            top = min(a_min, total - 1)
            return [top, max(1, total - top)]
        a = min(default_a, total - b_min)
        a = max(a_min, a)
        return [a, max(b_min, total - a)]

    saved_a = int(saved_a or 0)
    saved_b = int(saved_b or 0)
    saved_total = saved_a + saved_b
    if saved_a <= 0 or saved_b <= 0 or saved_total <= 0:
        return _defaults()

    if total <= 0:
        return [max(a_min, saved_a), max(b_min, saved_b)]

    drift = abs(saved_total - total) / float(max(total, 1))
    if drift > drift_ratio:
        a = int(round(total * (saved_a / float(saved_total))))
        b = total - a
    else:
        a, b = saved_a, saved_b
        if a + b != total and a + b > 0:
            a = int(round(total * (a / float(a + b))))
            b = total - a

    if a < a_min or b < b_min:
        return _defaults()
    return [a, b]
