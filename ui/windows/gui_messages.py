"""Info, error, and confirm dialogs for the main window."""

from ui.dialogs import AppMessageDialog


class MessageDialogsGuiMixin:
    """Shows the shared message dialogs."""

    def show_error_dialog(self, message, exc=None):
        from ui.dialogs.app_message import present_error_dialog

        present_error_dialog(
            self,
            message,
            exc,
            language=self.language,
            is_dark=self.is_dark_mode,
            page=self._current_nav_page_id(),
            title=str(self.texts.get("error_title") or ""),
        )

    def _current_nav_page_id(self) -> str:
        order = list(getattr(self, "_nav_page_order", ()) or ())
        pages = getattr(self, "pages", None)
        if not order or pages is None:
            return ""
        try:
            index = int(pages.currentIndex())
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_messages.py:current_nav_page")
            return ""
        if 0 <= index < len(order):
            return str(order[index])
        return ""

    def show_info_dialog(self, title, text, kind="info"):
        AppMessageDialog(
            title,
            text,
            kind=kind,
            parent=self,
            is_dark=self.is_dark_mode,
            language=self.language,
        ).exec()

    def show_confirm_dialog(self, title, text, kind="warning", *, confirm_text="", cancel_text=""):
        dialog = AppMessageDialog(
            title,
            text,
            kind=kind,
            parent=self,
            is_dark=self.is_dark_mode,
            language=self.language,
            confirm=True,
            confirm_text=confirm_text,
            cancel_text=cancel_text,
        )
        dialog.exec()
        return dialog.confirmed()
