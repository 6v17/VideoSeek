"""Video library and subtitle library. MainWindow inherits this one class."""

from ui.windows.gui_library import LibraryActionsMixin
from ui.windows.gui_library_index_issues import LibraryIndexIssuesMixin
from ui.windows.gui_library_indexing import LibraryIndexingGuiMixin
from ui.windows.library.chrome import LibraryChromeMixin
from ui.windows.library.texts import LibraryTextsMixin


class LibraryGuiMixin(
    LibraryTextsMixin,
    LibraryChromeMixin,
    LibraryActionsMixin,
    LibraryIndexingGuiMixin,
    LibraryIndexIssuesMixin,
):
    """Actions, indexing, index repair, copy, and busy state for both libraries."""
