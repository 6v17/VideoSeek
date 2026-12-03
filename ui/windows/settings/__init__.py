"""Settings page. MainWindow inherits this one class."""

from ui.windows.gui_settings import SettingsActionsMixin
from ui.windows.gui_settings_agent import SettingsAgentMixin
from ui.windows.gui_settings_sampling import SettingsSamplingMixin
from ui.windows.gui_settings_storage import SettingsStorageMixin
from ui.windows.gui_settings_team import SettingsTeamMixin
from ui.windows.settings.chrome import SettingsChromeMixin
from ui.windows.settings.texts import SettingsTextsMixin


class SettingsGuiMixin(
    SettingsTextsMixin,
    SettingsChromeMixin,
    SettingsActionsMixin,
    SettingsStorageMixin,
    SettingsTeamMixin,
    SettingsSamplingMixin,
    SettingsAgentMixin,
):
    """Load and save settings, storage, team share, sampling, and the local agent API."""
