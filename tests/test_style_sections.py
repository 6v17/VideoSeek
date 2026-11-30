"""The global stylesheet is several sections joined in a fixed order."""

import unittest

from ui.widgets.styles import (
    STYLE_TEMPLATE,
    _STYLE_CHROME,
    _STYLE_CONTROLS,
    _STYLE_DIALOGS,
    _STYLE_PAGES,
    _STYLE_SHELL,
)


class StyleSectionTests(unittest.TestCase):
    def test_sections_join_in_shell_order(self):
        sections = (
            _STYLE_SHELL,
            _STYLE_CONTROLS,
            _STYLE_PAGES,
            _STYLE_DIALOGS,
            _STYLE_CHROME,
        )
        self.assertEqual(STYLE_TEMPLATE, "".join(sections))
        cursor = 0
        for section in sections:
            found = STYLE_TEMPLATE.find(section, cursor)
            self.assertEqual(found, cursor)
            cursor += len(section)


if __name__ == "__main__":
    unittest.main()
