"""Whether settings actions stay available during startup migration."""


class SettingsChromeMixin:
    def set_settings_migration_locked(self, locked: bool) -> None:
        page = getattr(self, "settings_page", None)
        if page is None:
            return
        enabled = not bool(locked)
        save = getattr(page, "btn_save", None)
        if save is not None:
            # Unlock runs after every launch check. Save stays off until the form is dirty.
            save.setEnabled(enabled and bool(getattr(self, "_settings_dirty", False)))
        migrate = getattr(page, "btn_migrate_legacy_index", None)
        if migrate is not None:
            migrate.setEnabled(enabled)
