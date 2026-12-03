"""Whether settings actions stay available during startup migration."""


class SettingsChromeMixin:
    def set_settings_migration_locked(self, locked: bool) -> None:
        page = getattr(self, "settings_page", None)
        if page is None:
            return
        enabled = not bool(locked)
        for name in ("btn_save", "btn_migrate_legacy_index"):
            widget = getattr(page, name, None)
            if widget is not None:
                widget.setEnabled(enabled)
