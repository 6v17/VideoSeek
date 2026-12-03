"""Busy state and the subtitle controls addressed through the video library page."""


class LibraryChromeMixin:
    def set_library_resources_ready(self, ready: bool) -> None:
        enabled = bool(ready)
        self.library_page.btn_sync_db.setEnabled(enabled)
        self.library_page.btn_refresh_visual_library.setEnabled(enabled)

    def set_library_migration_locked(self, locked: bool) -> None:
        self.set_library_resources_ready(not locked)

    def _alias_dialogue_library_widgets(self) -> None:
        """Indexing addresses subtitle controls through the video library page."""
        dialogue = self.dialogue_page
        library = self.library_page
        for name in (
            "subtitle_video_tree",
            "dialogue_list",
            "dialogue_table_title",
            "dialogue_table_card",
            "btn_build_dialogue_index",
            "btn_reembed_dialogue",
            "btn_clear_dialogue",
            "btn_import_subtitle_srt",
            "btn_export_dialogue",
            "btn_refresh_dialogue_library",
            "btn_subtitle_sample_advanced",
            "btn_stop_dialogue_index",
            "lbl_subtitle_sample_interval",
            "lbl_subtitle_sample_strategy",
            "lbl_subtitle_ocr_batch",
            "input_subtitle_sample_interval",
            "input_subtitle_sample_strategy",
            "input_subtitle_ocr_batch",
            "subtitle_sample_advanced_row",
        ):
            setattr(library, name, getattr(dialogue, name))
