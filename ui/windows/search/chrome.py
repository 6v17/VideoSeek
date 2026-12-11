"""Whether the search button accepts a new query or stops the running one."""


class SearchChromeMixin:
    def set_search_enabled(self, enabled: bool) -> None:
        page = getattr(self, "search_page", None)
        button = getattr(page, "btn_search", None)
        if button is not None:
            button.setEnabled(bool(enabled))
            if enabled:
                button.setText((getattr(self, "texts", None) or {}).get("search", "Search"))

    def set_search_stop_mode(self) -> None:
        """While a search runs, the primary button becomes a stop switch."""
        page = getattr(self, "search_page", None)
        button = getattr(page, "btn_search", None)
        if button is None:
            return
        button.setText((getattr(self, "texts", None) or {}).get("stop_search", "Stop"))
        button.setEnabled(True)
