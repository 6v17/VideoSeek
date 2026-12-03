"""MainWindow keeps a single library feature entry."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class WindowLibraryEntryTests(unittest.TestCase):
    def test_main_window_inherits_one_library_entry(self):
        from ui.windows.gui import MainWindow
        from ui.windows.gui_library import LibraryActionsMixin
        from ui.windows.gui_library_index_issues import LibraryIndexIssuesMixin
        from ui.windows.gui_library_indexing import LibraryIndexingGuiMixin
        from ui.windows.library import LibraryGuiMixin

        bases = MainWindow.__bases__
        self.assertIn(LibraryGuiMixin, bases)
        self.assertNotIn(LibraryActionsMixin, bases)
        self.assertNotIn(LibraryIndexingGuiMixin, bases)
        self.assertNotIn(LibraryIndexIssuesMixin, bases)
        self.assertTrue(issubclass(LibraryGuiMixin, LibraryActionsMixin))
        self.assertTrue(issubclass(LibraryGuiMixin, LibraryIndexingGuiMixin))
        self.assertTrue(issubclass(LibraryGuiMixin, LibraryIndexIssuesMixin))
        self.assertTrue(hasattr(LibraryGuiMixin, "apply_library_texts"))
        self.assertTrue(hasattr(LibraryGuiMixin, "set_library_resources_ready"))

    def test_main_window_inherits_one_understanding_entry(self):
        from ui.windows.gui import MainWindow
        from ui.windows.gui_understanding import UnderstandingActionsMixin
        from ui.windows.gui_understanding_asr import UnderstandingAsrGuiMixin
        from ui.windows.gui_understanding_dialogue import UnderstandingDialogueMixin
        from ui.windows.gui_understanding_llm import UnderstandingLlmGuiMixin
        from ui.windows.gui_understanding_settings import UnderstandingSettingsMixin
        from ui.windows.gui_understanding_timeline import UnderstandingTimelineMixin
        from ui.windows.understanding import UnderstandingGuiMixin

        bases = MainWindow.__bases__
        self.assertIn(UnderstandingGuiMixin, bases)
        for mixin in (
            UnderstandingActionsMixin,
            UnderstandingSettingsMixin,
            UnderstandingTimelineMixin,
            UnderstandingDialogueMixin,
            UnderstandingLlmGuiMixin,
            UnderstandingAsrGuiMixin,
        ):
            self.assertNotIn(mixin, bases)
            self.assertTrue(issubclass(UnderstandingGuiMixin, mixin))
        self.assertTrue(hasattr(UnderstandingGuiMixin, "apply_understanding_texts"))
        self.assertTrue(hasattr(UnderstandingGuiMixin, "set_understanding_idle_status"))

    def test_main_window_inherits_one_preview_entry(self):
        from ui.windows.gui import MainWindow
        from ui.windows.gui_preview import PreviewActionsMixin
        from ui.windows.gui_preview_export import PreviewExportMixin
        from ui.windows.gui_preview_strip import PreviewStripMixin
        from ui.windows.gui_preview_surface import PreviewSurfaceGuiMixin
        from ui.windows.preview import PreviewGuiMixin

        bases = MainWindow.__bases__
        self.assertIn(PreviewGuiMixin, bases)
        for mixin in (
            PreviewActionsMixin,
            PreviewStripMixin,
            PreviewExportMixin,
            PreviewSurfaceGuiMixin,
        ):
            self.assertNotIn(mixin, bases)
            self.assertTrue(issubclass(PreviewGuiMixin, mixin))
        self.assertTrue(hasattr(PreviewGuiMixin, "apply_preview_texts"))

    def test_main_window_inherits_one_search_entry(self):
        from ui.windows.gui import MainWindow
        from ui.windows.gui_search_actions import SearchActionsGuiMixin
        from ui.windows.gui_search_panel_state import SearchPanelStateMixin
        from ui.windows.gui_search_scope import SearchScopeGuiMixin
        from ui.windows.search import SearchGuiMixin

        bases = MainWindow.__bases__
        self.assertIn(SearchGuiMixin, bases)
        for mixin in (SearchScopeGuiMixin, SearchPanelStateMixin, SearchActionsGuiMixin):
            self.assertNotIn(mixin, bases)
            self.assertTrue(issubclass(SearchGuiMixin, mixin))
        self.assertTrue(hasattr(SearchGuiMixin, "apply_search_texts"))
        self.assertTrue(hasattr(SearchGuiMixin, "set_search_enabled"))
