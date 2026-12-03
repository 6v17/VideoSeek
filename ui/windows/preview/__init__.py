"""Search preview. MainWindow inherits this one class."""

from ui.windows.gui_preview import PreviewActionsMixin
from ui.windows.gui_preview_export import PreviewExportMixin
from ui.windows.gui_preview_strip import PreviewStripMixin
from ui.windows.gui_preview_surface import PreviewSurfaceGuiMixin
from ui.windows.preview.texts import PreviewTextsMixin


class PreviewGuiMixin(
    PreviewTextsMixin,
    PreviewActionsMixin,
    PreviewStripMixin,
    PreviewExportMixin,
    PreviewSurfaceGuiMixin,
):
    """Playback, the candidate strip, export, and the native preview surface."""
