"""In-memory cache for search-result thumbnail images (QImage, not QPixmap)."""

from __future__ import annotations

from collections import OrderedDict
from threading import Lock


_DEFAULT_MAX_BYTES = 256 * 1024 * 1024
_FALLBACK_ENTRY_BYTES = 64 * 1024


def _detached_qimage(image):
    """Return a QImage the caller can use without sharing implicit data.

    Non-image stand-ins used by tests are returned unchanged.
    """
    try:
        from PySide6.QtGui import QImage
    except Exception:
        return image
    if not isinstance(image, QImage):
        return image
    detached = image.copy()
    if detached.isNull():
        return image
    return detached


def _image_footprint_bytes(image) -> int:
    """Estimated RAM footprint of one cached entry, for the byte budget."""
    for attr in ("sizeInBytes", "byteCount"):
        size_fn = getattr(image, attr, None)
        if not callable(size_fn):
            continue
        try:
            value = int(size_fn())
        except Exception:
            continue
        if value > 0:
            return value
    return _FALLBACK_ENTRY_BYTES


class ThumbPixmapCache:
    """LRU cache of worker-thread-safe thumbnail images.

    Stores a detached ``QImage`` (or opaque stand-ins in tests). ``get`` returns
    another detach so the GUI thread and a loader never share one QImage.
    Callers on the GUI thread convert to ``QPixmap`` before painting.

    Evicts least-recently-used entries once either the entry count or the
    estimated byte budget is exceeded, so large thumbnails cannot inflate
    memory without bound.
    """

    def __init__(self, max_entries: int = 256, max_bytes: int | None = None):
        self._max_entries = max(1, int(max_entries))
        self._max_bytes = _DEFAULT_MAX_BYTES if max_bytes is None else max(1, int(max_bytes))
        self._entries: OrderedDict[tuple, object] = OrderedDict()
        self._total_bytes = 0
        self._lock = Lock()

    @property
    def total_bytes(self) -> int:
        return self._total_bytes

    @staticmethod
    def make_key(video_path: str, thumb_time: float, width: int, height: int) -> tuple:
        return (
            str(video_path or "").strip(),
            round(float(thumb_time), 2),
            int(width),
            int(height),
        )

    def get(self, key):
        with self._lock:
            image = self._entries.get(key)
            if image is not None:
                self._entries.move_to_end(key)
        if image is None:
            return None
        return _detached_qimage(image)

    def put(self, key, image) -> None:
        if image is None:
            return
        stored = _detached_qimage(image)
        size = _image_footprint_bytes(stored)
        with self._lock:
            old = self._entries.pop(key, None)
            if old is not None:
                self._total_bytes -= _image_footprint_bytes(old)
            self._entries[key] = stored
            self._total_bytes += size
            while len(self._entries) > self._max_entries or self._total_bytes > self._max_bytes:
                _, evicted = self._entries.popitem(last=False)
                self._total_bytes -= _image_footprint_bytes(evicted)


def result_thumb_key(
    video_path: str,
    start_sec: float,
    end_sec: float,
    width: int,
    height: int,
    peak_sec: float | None = None,
) -> tuple:
    """Same key the thumbnail loader stores, so a view switch can reuse the image."""
    from src.media.thumbnail import preview_sample_time

    if peak_sec is None:
        sample = preview_sample_time(start_sec, end_sec)
    else:
        sample = max(0.0, float(peak_sec))
    return ThumbPixmapCache.make_key(video_path, sample, width, height)


_GLOBAL_CACHE = ThumbPixmapCache(max_entries=2048)


def get_thumb_cache() -> ThumbPixmapCache:
    return _GLOBAL_CACHE
