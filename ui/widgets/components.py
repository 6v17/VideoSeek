"""Stable import path for widgets that now live in their own modules."""

from ui.widgets.library_page import DialogueLibraryRow as DialogueLibraryRow
from ui.widgets.library_page import LibraryPage as LibraryPage
from ui.widgets.no_wheel import (
    NoWheelComboBox as NoWheelComboBox,
    NoWheelDoubleSpinBox as NoWheelDoubleSpinBox,
    NoWheelSlider as NoWheelSlider,
    NoWheelSpinBox as NoWheelSpinBox,
)
from ui.widgets.search_page import SearchPage as SearchPage
from ui.widgets.setting_fields import ClickableLabel as ClickableLabel
from ui.widgets.setting_fields import SamplingRuleRow as SamplingRuleRow
from ui.widgets.setting_fields import SettingDetailPopup as SettingDetailPopup
from ui.widgets.setting_fields import fallback_text as fallback_text
from ui.widgets.sidebar import NavigationSidebar as NavigationSidebar
