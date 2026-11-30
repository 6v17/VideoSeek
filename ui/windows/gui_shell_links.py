"""About, donate, and the sidebar / top-bar link icons."""

from src.services.donate_service import get_donate_payload
from ui.dialogs import AboutDialog, DonateDialog
from ui.dialogs.html_links import open_html_link
from ui.widgets.sidebar_icons import (
    bilibili_toolbar_icon,
    donate_toolbar_icon,
    github_toolbar_icon,
    help_toolbar_icon,
    qq_toolbar_icon,
    sidebar_toolbar_icon_size,
    theme_toolbar_icon,
)


class ShellLinksGuiMixin:
    """Opens about and donate, and refreshes the shell link icons."""

    def show_about(self):
        AboutDialog(
            self,
            self.is_dark_mode,
            self.language,
            version_info=self.version_info,
            about=self.about_payload,
        ).exec()

    def show_donate(self):
        DonateDialog(
            self,
            is_dark=self.is_dark_mode,
            language=self.language,
            donate=get_donate_payload(),
        ).exec()

    def open_github(self):
        self._open_social_link("github_url")

    def open_bilibili(self):
        self._open_social_link("bilibili_url")

    def open_qq(self):
        self._open_social_link("qq_url")

    def _open_social_link(self, key: str):
        url = str(get_donate_payload().get(key, "") or "").strip()
        if url:
            open_html_link(url)

    def _refresh_sidebar_icon_buttons(self, texts=None):
        t = texts or self.texts
        social = get_donate_payload()
        icon_size = sidebar_toolbar_icon_size()
        dark = bool(self.is_dark_mode)
        self.sidebar.apply_nav_icons(is_dark=dark)
        bar = getattr(self, "top_bar", None)
        if bar is not None:
            theme_tip = t["theme_switch_to_light"] if dark else t["theme_switch_to_dark"]
            bar.btn_theme.setText("")
            bar.btn_theme.setIcon(theme_toolbar_icon(is_dark=dark))
            bar.btn_theme.setIconSize(icon_size)
            bar.btn_theme.setToolTip(theme_tip)
            bar.btn_github.setIcon(github_toolbar_icon(is_dark=dark))
            bar.btn_github.setIconSize(icon_size)
            bar.btn_github.setToolTip(t["sidebar_github_tooltip"])
            bar.btn_github.setVisible(bool(social.get("github_url")))
            bar.btn_help.setIcon(help_toolbar_icon(is_dark=dark))
            bar.btn_help.setIconSize(icon_size)
            bar.btn_help.setToolTip(t.get("topbar_help_tooltip", "帮助"))
        self.sidebar.btn_donate.setText("")
        self.sidebar.btn_donate.setIcon(donate_toolbar_icon(is_dark=dark))
        self.sidebar.btn_donate.setIconSize(icon_size)
        self.sidebar.btn_donate.setToolTip(t["donate_tooltip"])

        has_bilibili = bool(social.get("bilibili_url"))
        self.sidebar.btn_bilibili.setIcon(bilibili_toolbar_icon(is_dark=dark))
        self.sidebar.btn_bilibili.setIconSize(icon_size)
        self.sidebar.btn_bilibili.setToolTip(t["sidebar_bilibili_tooltip"])
        self.sidebar.btn_bilibili.setVisible(has_bilibili)

        has_qq = bool(social.get("qq_url"))
        self.sidebar.btn_qq.setIcon(qq_toolbar_icon(is_dark=dark))
        self.sidebar.btn_qq.setIconSize(icon_size)
        self.sidebar.btn_qq.setToolTip(t["sidebar_qq_tooltip"])
        self.sidebar.btn_qq.setVisible(has_qq)
