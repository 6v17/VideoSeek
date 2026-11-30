"""Show and hide the navigation sidebar."""

from PySide6.QtCore import Qt, QTimer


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
