"""Show and hide the navigation sidebar."""

from PySide6.QtCore import Qt, QEvent, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QToolButton, QVBoxLayout, QWidget

from ui.widgets.components import NavigationSidebar
from ui.widgets.scaffold import TopBar, make_runtime_inline_tip


class SidebarGuiMixin:
    """Collapses the nav column and keeps a restore button on the top bar."""

    def _toggle_sidebar(self) -> None:
        self._set_sidebar_hidden(not getattr(self, "_sidebar_hidden", False))

    def _set_sidebar_hidden(self, hidden: bool) -> None:
        """Hide the nav column the way VS Code hides the primary side bar."""
        hidden = bool(hidden)
        self._sidebar_hidden = hidden
        sidebar = getattr(self, "sidebar", None)
        if sidebar is not None:
            sidebar.setVisible(not hidden)
        self._place_sidebar_restore()
        QTimer.singleShot(0, self._give_search_preview_room)

    def _place_sidebar_restore(self) -> None:
        button = getattr(self, "btn_sidebar_restore", None)
        bar = getattr(self, "top_bar", None)
        if button is None or bar is None:
            return
        layout = bar.layout()
        if layout is None:
            return
        hidden = bool(getattr(self, "_sidebar_hidden", False)) and bar.isVisible()
        in_bar = layout.indexOf(button) >= 0
        if hidden:
            if not in_bar:
                layout.insertWidget(0, button, 0, Qt.AlignmentFlag.AlignVCenter)
            button.show()
            return
        if in_bar:
            layout.removeWidget(button)
        button.hide()
        root = getattr(self, "_app_root", None)
        if root is not None and button.parentWidget() is not root:
            button.setParent(root)

    def _give_search_preview_room(self) -> None:
        page = getattr(self, "search_page", None)
        adopt = getattr(page, "adopt_preview_width", None)
        if callable(adopt):
            adopt()

    def _build_window_chrome(self, main_layout, central):
        """Build the sidebar, restore button, and top bar."""
        self.sidebar = NavigationSidebar()
        self.sidebar.collapse_requested.connect(lambda: self._set_sidebar_hidden(True))
        main_layout.addWidget(self.sidebar)
        self._sidebar_hidden = False
        self.btn_sidebar_restore = QToolButton(central)
        self.btn_sidebar_restore.setObjectName("SidebarIconButton")
        self.btn_sidebar_restore.setText("»")
        self.btn_sidebar_restore.setToolTip("显示侧边栏 (Ctrl+B)")
        self.btn_sidebar_restore.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sidebar_restore.setFixedSize(28, 28)
        self.btn_sidebar_restore.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.btn_sidebar_restore.clicked.connect(lambda: self._set_sidebar_hidden(False))
        self.btn_sidebar_restore.hide()
        self._sidebar_shortcut = QShortcut(QKeySequence("Ctrl+B"), self)
        self._sidebar_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._sidebar_shortcut.activated.connect(self._toggle_sidebar)

        content_column = QWidget()
        content_column.setObjectName("ContentColumn")
        column_layout = QVBoxLayout(content_column)
        column_layout.setContentsMargins(0, 0, 0, 0)
        column_layout.setSpacing(0)
        self.top_bar = TopBar()
        column_layout.addWidget(self.top_bar)
        self.runtime_banner, self.runtime_banner_text, self.runtime_banner_action = (
            make_runtime_inline_tip(self.top_bar)
        )
        self.top_bar.place_status_tip(self.runtime_banner)
        return content_column

    def _on_shell_resize(self, watched, event) -> None:
        """Keep the sidebar restore button on the top bar when the window resizes."""
        if event.type() == QEvent.Type.Resize and watched is getattr(self, "_app_root", None):
            self._place_sidebar_restore()
