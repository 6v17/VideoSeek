"""Left navigation column."""

from PySide6.QtCore import QSize, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.button_roles import set_button_role
from ui.widgets.layout import COMPONENT_SIZES
from ui.widgets.sidebar_activity import SidebarActivity

def _apply_sidebar_footer_icon_size(button: QToolButton) -> None:
    height = COMPONENT_SIZES["sidebar_action_height"]
    button.setFixedHeight(height)
    button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)


def _make_sidebar_icon_button() -> QToolButton:
    button = QToolButton()
    button.setObjectName("SidebarIconButton")
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
    button.setIconSize(QSize(20, 20))
    _apply_sidebar_footer_icon_size(button)
    return button


class NavigationSidebar(QWidget):
    collapse_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("NavSidebar")
        self.setFixedWidth(COMPONENT_SIZES["sidebar_width"])

        self._nav_layout = QVBoxLayout(self)
        layout = self._nav_layout
        layout.setContentsMargins(0, 0, 0, 8)
        layout.setSpacing(0)

        self.brand_header = QWidget()
        self.brand_header.setObjectName("BrandHeader")
        self.brand_header.setFixedHeight(46)
        header_layout = QHBoxLayout(self.brand_header)
        header_layout.setContentsMargins(16, 0, 8, 0)
        header_layout.setSpacing(6)
        self.title = QLabel("VideoSeek")
        self.title.setObjectName("BrandTitle")
        self.btn_collapse = QToolButton()
        self.btn_collapse.setObjectName("SidebarIconButton")
        self.btn_collapse.setText("«")
        self.btn_collapse.setToolTip("隐藏侧边栏 (Ctrl+B)")
        self.btn_collapse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_collapse.setFixedSize(28, 28)
        self.btn_collapse.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.btn_collapse.clicked.connect(self.collapse_requested.emit)
        self.btn_sidebar_more = QToolButton()
        self.btn_sidebar_more.setObjectName("SidebarIconButton")
        self.btn_sidebar_more.setText("…")
        self.btn_sidebar_more.setToolTip("更多")
        self.btn_sidebar_more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sidebar_more.setFixedSize(28, 28)
        self.btn_sidebar_more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.btn_sidebar_more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._sidebar_more_menu = QMenu(self.btn_sidebar_more)
        self._sidebar_more_menu.aboutToShow.connect(self._fill_sidebar_more_menu)
        self.btn_sidebar_more.setMenu(self._sidebar_more_menu)
        self.btn_sidebar_more.hide()
        header_layout.addWidget(self.title, 1)
        header_layout.addWidget(self.btn_sidebar_more, 0, Qt.AlignmentFlag.AlignVCenter)
        header_layout.addWidget(self.btn_collapse, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.brand_header)

        self._brand_host = QWidget()
        brand_layout = QVBoxLayout(self._brand_host)
        brand_layout.setContentsMargins(16, 0, 16, 8)
        brand_layout.setSpacing(8)
        self.subtitle = QLabel("Local video search workspace")
        self.subtitle.setObjectName("BrandSubtitle")
        self.subtitle.setWordWrap(True)
        brand_layout.addWidget(self.subtitle)

        self.hero_card = QFrame()
        self.hero_card.setObjectName("HeroCard")
        self.hero_card.setMinimumHeight(0)
        self.hero_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        hero_layout = QVBoxLayout(self.hero_card)
        hero_layout.setContentsMargins(12, 10, 12, 10)
        hero_layout.setSpacing(4)
        self.hero_tag = QLabel("WORKSPACE")
        self.hero_tag.setObjectName("HeroTag")
        self.hero_title = QLabel("Operate search, indexing, and settings separately")
        self.hero_title.setObjectName("HeroTitle")
        self.hero_title.setWordWrap(True)
        self.hero_body = QLabel("A cleaner shell for search, libraries, and runtime controls.")
        self.hero_body.setObjectName("HeroBody")
        self.hero_body.setWordWrap(True)
        hero_layout.addWidget(self.hero_tag)
        hero_layout.addWidget(self.hero_title)
        hero_layout.addWidget(self.hero_body)
        brand_layout.addWidget(self.hero_card)
        self._brand_host.hide()
        layout.addWidget(self._brand_host)

        self._nav_buttons: dict[str, QPushButton] = {}
        self._nav_list = QWidget(self)
        self._nav_list_layout = QVBoxLayout(self._nav_list)
        self._nav_list_layout.setContentsMargins(10, 8, 10, 0)
        self._nav_list_layout.setSpacing(6)
        self.btn_page_search = self._build_nav_button("Search", checked=True)
        self.btn_page_library = self._build_nav_button("Libraries")
        self.btn_page_dialogue = self._build_nav_button("Subtitles")
        self.btn_page_gallery = self._build_nav_button("Gallery")
        self.btn_page_understanding = self._build_nav_button("Evidence")
        self.btn_page_settings = self._build_nav_button("Settings")
        self._nav_rule_tasks = self._build_nav_rule()
        self._nav_rule_settings = self._build_nav_rule()
        for page_id, button in (
            ("search", self.btn_page_search),
            ("library", self.btn_page_library),
            ("dialogue", self.btn_page_dialogue),
            ("gallery", self.btn_page_gallery),
        ):
            self._nav_buttons[page_id] = button
            self._nav_list_layout.addWidget(button)
        self._nav_list_layout.addWidget(self._nav_rule_tasks)
        self._nav_buttons["understanding"] = self.btn_page_understanding
        self._nav_list_layout.addWidget(self.btn_page_understanding)
        self._nav_list_layout.addWidget(self._nav_rule_settings)
        self._nav_buttons["settings"] = self.btn_page_settings
        self._nav_list_layout.addWidget(self.btn_page_settings)
        layout.addWidget(self._nav_list)
        self.runtime_hint = QLabel("")
        self.runtime_hint.setObjectName("StatusLabel")
        self.runtime_hint.setWordWrap(True)
        self.runtime_hint.setContentsMargins(12, 0, 12, 0)
        self.runtime_hint.hide()
        layout.addWidget(self.runtime_hint)
        layout.addStretch()

        self.activity = SidebarActivity(self)
        layout.addWidget(self.activity)

        self.btn_notice = QPushButton("Notes")
        set_button_role(self.btn_notice, "GhostButton", chrome="sidebarFooter")
        self.btn_about = QPushButton("About")
        set_button_role(self.btn_about, "GhostButton", chrome="sidebarFooterGhost")
        self.btn_language = QPushButton("EN")
        set_button_role(self.btn_language, "GhostButton", chrome="sidebarFooterGhost")

        self.footer_icon_row = QWidget()
        self.footer_icon_row.setObjectName("SidebarFooterIcons")
        footer_icon_layout = QHBoxLayout(self.footer_icon_row)
        footer_icon_layout.setContentsMargins(0, 0, 0, 0)
        footer_icon_layout.setSpacing(6)

        self.btn_donate = _make_sidebar_icon_button()
        self.btn_bilibili = _make_sidebar_icon_button()
        self.btn_qq = _make_sidebar_icon_button()
        self._footer_icon_buttons = (self.btn_donate, self.btn_bilibili, self.btn_qq)

        for button in self._footer_icon_buttons:
            footer_icon_layout.addWidget(button, 1)

        self._footer_host = QWidget()
        footer_layout = QVBoxLayout(self._footer_host)
        footer_layout.setContentsMargins(12, 8, 12, 0)
        footer_layout.setSpacing(8)
        self.btn_notice.setCursor(Qt.PointingHandCursor)
        self.btn_notice.setFixedHeight(COMPONENT_SIZES["sidebar_action_height"])
        footer_layout.addWidget(self.btn_notice)

        self.footer_meta_row = QWidget()
        meta_layout = QHBoxLayout(self.footer_meta_row)
        meta_layout.setContentsMargins(0, 0, 0, 0)
        meta_layout.setSpacing(0)
        footer_split = QFrame(self.footer_meta_row)
        footer_split.setObjectName("SidebarFooterSplit")
        footer_split.setFrameShape(QFrame.Shape.NoFrame)
        for button in (self.btn_about, self.btn_language):
            button.setCursor(Qt.PointingHandCursor)
            button.setFixedHeight(COMPONENT_SIZES["sidebar_action_height"])
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        meta_layout.addWidget(self.btn_about, 1)
        meta_layout.addWidget(footer_split, 0, Qt.AlignmentFlag.AlignVCenter)
        meta_layout.addWidget(self.btn_language, 1)
        footer_layout.addWidget(self.footer_meta_row)

        for button in self._footer_icon_buttons:
            button.setCursor(Qt.PointingHandCursor)

        footer_layout.addWidget(self.footer_icon_row)
        layout.addWidget(self._footer_host)
        self._sidebar_fitting = False

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        height = int(self.height())
        # Already on the roomy plan and the window is only getting taller:
        # maximizing must not remeasure the whole sidebar on every animation frame.
        if (
            getattr(self, "_sidebar_plan", "") == "full"
            and int(getattr(self, "_sidebar_fit_height", 0) or 0) > 0
            and height >= int(self._sidebar_fit_height)
        ):
            self._sidebar_fit_height = height
            return
        timer = getattr(self, "_sidebar_fit_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(40)
            timer.timeout.connect(self.fit_to_height)
            self._sidebar_fit_timer = timer
        timer.start()

    def fit_to_height(self) -> None:
        """Drop marketing chrome, then footer icons, as the sidebar gets shorter.

        Button heights stay at the roomy size until both of those are already gone.
        """
        if self._sidebar_fitting:
            return
        height = int(self.height())
        if height < 120:
            return
        self._sidebar_fitting = True
        try:
            for plan in ("full", "no_hero", "folded", "compact"):
                self._apply_sidebar_plan(plan)
                self._nav_layout.activate()
                needed = self._sidebar_needed_height()
                if needed <= height + 2:
                    break
        finally:
            self._sidebar_fitting = False
        self._sidebar_fit_height = int(self.height())

    def _sidebar_needed_height(self) -> int:
        width = max(int(self.width()), int(COMPONENT_SIZES["sidebar_width"]))
        layout = self._nav_layout
        if layout.hasHeightForWidth():
            return int(layout.heightForWidth(width))
        return int(layout.sizeHint().height())

    def _apply_sidebar_plan(self, plan: str) -> None:
        compact = plan == "compact"
        self._nav_layout.setSpacing(0)
        self._nav_layout.setContentsMargins(0, 0, 0, 8 if compact else 8)
        nav_h = int(
            COMPONENT_SIZES["nav_button_height_floor" if compact else "nav_button_height"]
        )
        foot_h = int(COMPONENT_SIZES["sidebar_action_height_floor" if compact else "sidebar_action_height"])
        for button in self._nav_buttons.values():
            button.setFixedHeight(nav_h)
        for button in (self.btn_notice, self.btn_about, self.btn_language):
            button.setFixedHeight(foot_h)
        for button in self._footer_icon_buttons:
            button.setFixedHeight(foot_h)
        self._sidebar_plan = plan
        self._brand_host.hide()
        self.hero_card.setVisible(False)
        show_icons = plan in {"full", "no_hero"}
        self.footer_icon_row.setVisible(show_icons)
        self.btn_sidebar_more.setVisible(not show_icons)
        self.activity.setVisible(show_icons)

    def apply_nav_icons(self, *, is_dark: bool) -> None:
        from ui.widgets.sidebar_icons import nav_page_icon

        for page_id, button in self._nav_buttons.items():
            button.setIcon(nav_page_icon(page_id, is_dark=is_dark))
            button.setIconSize(QSize(18, 18))

    def _fill_sidebar_more_menu(self) -> None:
        menu = self._sidebar_more_menu
        menu.clear()
        for button in self._footer_icon_buttons:
            if button.isHidden():
                continue
            label = button.toolTip() or button.text() or " "
            action = menu.addAction(label)
            action.triggered.connect(lambda _checked=False, target=button: target.click())

    def _build_nav_rule(self) -> QFrame:
        rule = QFrame(self._nav_list)
        rule.setObjectName("NavRule")
        rule.setFrameShape(QFrame.Shape.HLine)
        rule.setFrameShadow(QFrame.Shadow.Plain)
        return rule

    def _build_nav_button(self, text, checked=False):
        button = QPushButton(text)
        set_button_role(button, "GhostButton", chrome="nav")
        button.setCheckable(True)
        button.setChecked(checked)
        button.setCursor(Qt.PointingHandCursor)
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        compact = getattr(self, "_sidebar_plan", "full") == "compact"
        button.setFixedHeight(
            int(COMPONENT_SIZES["nav_button_height_floor" if compact else "nav_button_height"])
        )
        return button

    def register_nav_page(self, page_id: str, label: str, *, insert_after: str = "understanding"):
        """Insert an optional nav button after ``insert_after`` (plugin pages)."""
        page_id = str(page_id or "").strip()
        if not page_id:
            raise ValueError("page_id is required")
        existing = self._nav_buttons.get(page_id)
        if existing is not None:
            return existing
        button = self._build_nav_button(str(label or page_id))
        self._nav_buttons[page_id] = button
        setattr(self, f"btn_page_{page_id}", button)
        anchor = self._nav_buttons.get(str(insert_after or "").strip())
        if anchor is not None:
            idx = self._nav_list_layout.indexOf(anchor)
            self._nav_list_layout.insertWidget(idx + 1, button)
        else:
            settings_btn = self._nav_buttons.get("settings")
            if settings_btn is not None:
                idx = self._nav_list_layout.indexOf(settings_btn)
                self._nav_list_layout.insertWidget(idx, button)
            else:
                self._nav_list_layout.addWidget(button)
        return button

    def nav_button(self, page_id: str):
        return self._nav_buttons.get(str(page_id or "").strip())

    def set_current_page(self, page_name):
        target = str(page_name or "").strip()
        for name, button in self._nav_buttons.items():
            button.setChecked(name == target)
