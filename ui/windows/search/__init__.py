"""Search page. MainWindow inherits this one class."""

from ui.windows.gui_search_actions import SearchActionsGuiMixin
from ui.windows.gui_search_panel_state import SearchPanelStateMixin
from ui.windows.gui_search_scope import SearchScopeGuiMixin
from ui.windows.search.chrome import SearchChromeMixin
from ui.windows.search.texts import SearchTextsMixin


class SearchGuiMixin(
    SearchTextsMixin,
    SearchChromeMixin,
    SearchScopeGuiMixin,
    SearchPanelStateMixin,
    SearchActionsGuiMixin,
):
    """Scope, the search bar, running a query, copy, and whether search can start."""
