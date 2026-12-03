"""Cold start. MainWindow inherits this one class."""

from ui.windows.gui_startup_finish import StartupFinishGuiMixin
from ui.windows.gui_startup_migration import StartupMigrationGuiMixin
from ui.windows.gui_startup_notices import StartupNoticesGuiMixin


class StartupGuiMixin(
    StartupMigrationGuiMixin,
    StartupNoticesGuiMixin,
    StartupFinishGuiMixin,
):
    """The migration check, startup notices, and the work after the first paint."""
