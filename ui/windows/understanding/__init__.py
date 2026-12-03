"""Understanding page. MainWindow inherits this one class."""

from ui.windows.gui_understanding import UnderstandingActionsMixin
from ui.windows.gui_understanding_asr import UnderstandingAsrGuiMixin
from ui.windows.gui_understanding_dialogue import UnderstandingDialogueMixin
from ui.windows.gui_understanding_llm import UnderstandingLlmGuiMixin
from ui.windows.gui_understanding_settings import UnderstandingSettingsMixin
from ui.windows.gui_understanding_timeline import UnderstandingTimelineMixin
from ui.windows.understanding.texts import UnderstandingTextsMixin


class UnderstandingGuiMixin(
    UnderstandingTextsMixin,
    UnderstandingSettingsMixin,
    UnderstandingTimelineMixin,
    UnderstandingActionsMixin,
    UnderstandingDialogueMixin,
    UnderstandingLlmGuiMixin,
    UnderstandingAsrGuiMixin,
):
    """Generation, timeline, dialogue, ASR, LLM, copy, and idle status."""
