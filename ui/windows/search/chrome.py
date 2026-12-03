"""Whether the search button accepts a new query."""


class SearchChromeMixin:
    def set_search_enabled(self, enabled: bool) -> None:
        page = getattr(self, "search_page", None)
        button = getattr(page, "btn_search", None)
        if button is not None:
            button.setEnabled(bool(enabled))
