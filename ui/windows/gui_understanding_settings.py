"""Understanding service, mode, and prompt settings."""

from __future__ import annotations


from PySide6.QtCore import Qt

from src.app.config import load_config, save_config, DEFAULT_CONFIG
from src.services.understanding_resource_service import (
    REMOTE_VLM_MODE_CLOUD,
    REMOTE_VLM_MODE_LOCAL,
    REMOTE_VLM_PRESET_CUSTOM,
    get_remote_vlm_api_key_for_preset,
    get_remote_vlm_preset_defaults,
    list_remote_vlm_preset_ids,
    normalize_remote_vlm_api_keys,
    normalize_remote_vlm_provider_mode,
    set_remote_vlm_api_key_for_preset,
)
from ui.workers import RemoteVlmConnectionTestWorker




class _UnderstandingConfigHost:
    """VLM connection fields live on the services dialog; language/prompts stay on the page."""

    __slots__ = ("_window",)

    def __init__(self, window):
        self._window = window

    def __getattr__(self, name):
        window = self._window
        dialog = getattr(window, "understanding_services_dialog", None)
        form = getattr(dialog, "vlm_form", None) if dialog is not None else None
        page = getattr(window, "understanding_page", None)
        for owner in (form, dialog, page):
            if owner is not None and hasattr(owner, name):
                return getattr(owner, name)
        raise AttributeError(name)



class UnderstandingSettingsMixin:
    """Mode, VLM provider, prompts, and connection tests; mixed into MainWindow."""

    def _understanding_config_widgets(self):
        if getattr(self, "understanding_page", None) is None:
            return None
        return _UnderstandingConfigHost(self)

    def load_understanding_settings(self, *, refresh_status: bool = True):
        page = self._understanding_config_widgets()
        if page is None:
            return
        try:
            config = load_config()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_understanding_settings.py:77')
            self.show_error_dialog(self.texts.get("understanding_config_load_failed", "Failed to load settings."), exc)
            return
        from src.services.understanding_resource_service import get_remote_vlm_settings

        remote_vlm = dict(get_remote_vlm_settings(config))
        self._remote_vlm_api_keys = normalize_remote_vlm_api_keys(remote_vlm.get("api_keys"))
        self._populate_vlm_provider_mode_options(remote_vlm.get("provider_mode", REMOTE_VLM_MODE_LOCAL))
        self._populate_vlm_provider_preset_options(
            remote_vlm.get("provider_mode", REMOTE_VLM_MODE_LOCAL),
            remote_vlm.get("provider_preset", "lm_studio"),
        )
        page.input_remote_vlm_base_url.setText(str(remote_vlm.get("base_url", "") or ""))
        page.input_remote_vlm_api_key.setText(
            get_remote_vlm_api_key_for_preset(
                remote_vlm,
                remote_vlm.get("provider_preset", "lm_studio"),
                mode=remote_vlm.get("provider_mode", REMOTE_VLM_MODE_LOCAL),
            )
        )
        page.input_remote_vlm_model.setText(str(remote_vlm.get("model", "") or ""))
        self._sync_vlm_provider_ui()
        self._remember_vlm_ui_selection(page)
        self._populate_understanding_caption_language_options(remote_vlm.get("caption_language", "zh"))
        self._populate_understanding_mode_options(remote_vlm.get("understanding_mode", "tags"))
        page.input_caption_concurrency.setValue(
            max(1, min(4, int(remote_vlm.get("concurrency", 2) or 2)))
        )
        self._load_vlm_prompt_editors(remote_vlm)
        self._sync_understanding_mode_ui()
        self._load_llm_settings(config)
        self._load_asr_settings(config)
        self.understanding_settings_applied = True
        if refresh_status:
            self.refresh_understanding_settings_status()

    def current_understanding_mode(self) -> str:
        from src.services.understanding_resource_service import (
            UNDERSTANDING_MODE_TAGS,
            normalize_understanding_mode,
        )

        page = getattr(self, "understanding_page", None)
        combo = getattr(page, "input_understanding_mode", None) if page is not None else None
        if combo is not None:
            data = combo.currentData(Qt.ItemDataRole.UserRole)
            if data:
                return normalize_understanding_mode(data)
        return UNDERSTANDING_MODE_TAGS

    def _populate_understanding_mode_options(self, active_mode=None) -> None:
        page = getattr(self, "understanding_page", None)
        if page is None or not hasattr(page, "input_understanding_mode"):
            return
        from src.services.understanding_resource_service import (
            UNDERSTANDING_MODE_MOTION,
            UNDERSTANDING_MODE_TAGS,
            normalize_understanding_mode,
        )

        combo = page.input_understanding_mode
        active = normalize_understanding_mode(active_mode or UNDERSTANDING_MODE_TAGS)
        if active not in {UNDERSTANDING_MODE_TAGS, UNDERSTANDING_MODE_MOTION}:
            active = UNDERSTANDING_MODE_TAGS
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(self.texts.get("understanding_mode_tags", "AI Tagging"), UNDERSTANDING_MODE_TAGS)
        combo.addItem(self.texts.get("understanding_mode_motion", "AI Editing"), UNDERSTANDING_MODE_MOTION)
        index = combo.findData(active)
        combo.setCurrentIndex(0 if index < 0 else index)
        combo.blockSignals(False)

    def _on_understanding_mode_changed(self, *_args) -> None:
        self.persist_understanding_job_options()
        self._sync_understanding_mode_ui(reload_timeline=True)

    def _sync_understanding_mode_ui(self, *, reload_timeline: bool = False, reload_dialogue: bool = False):
        page = self._understanding_config_widgets()
        if page is None:
            return
        from src.services.understanding_resource_service import UNDERSTANDING_MODE_MOTION

        is_motion = self.current_understanding_mode() == UNDERSTANDING_MODE_MOTION
        if is_motion:
            page.btn_generate_evidence.setText(
                self.texts.get("understanding_generate_motion_button", "Visual understanding")
            )
            page.btn_generate_batch.setText(
                self.texts.get("understanding_generate_batch_motion", "Batch change notes")
            )
            page.chunk_detail_title.setText(
                self.texts.get("understanding_chunk_detail_title_motion", "Visual understanding")
            )
            if hasattr(page, "generate_title"):
                page.generate_title.setText(
                    self.texts.get(
                        "understanding_step_generate_title_motion",
                        "3. Visual understanding",
                    )
                )
            if hasattr(page, "generate_hint"):
                generate_tip = self.texts.get(
                    "understanding_step_generate_hint_motion",
                    "Run visual understanding before the edit plan when you can.",
                )
                page.generate_hint.setText(generate_tip)
                if hasattr(page, "generate_title"):
                    page.generate_title.setToolTip(generate_tip)
            if hasattr(page, "select_hint"):
                page.select_hint.setText(
                    self.texts.get("understanding_step_select_hint_motion", page.select_hint.text())
                )
            if hasattr(page, "header"):
                page.header.subtitle.hide()
            page.btn_evidence_details.setText(
                self.texts.get(
                    "library_evidence_detail_motion",
                    self.texts.get("library_evidence_detail", "Change history"),
                )
            )
            if hasattr(page, "order_workflow_cards"):
                page.order_workflow_cards(recap_first=True)
            if hasattr(page, "dialogue_title"):
                page.dialogue_title.setText(
                    self.texts.get("understanding_step_dialogue_title_motion", "2. Extract lines")
                )
            if hasattr(page, "export_title"):
                page.export_title.setText(
                    self.texts.get("understanding_step_export_title_motion", "4. Edit plan")
                )
            if hasattr(page, "export_hint"):
                export_tip = self.texts.get("understanding_step_export_hint_motion", "")
                page.export_hint.setText(export_tip)
                if hasattr(page, "export_title"):
                    page.export_title.setToolTip(export_tip)
        else:
            page.btn_generate_evidence.setText(
                self.texts.get("understanding_generate_tags_button", "Generate tags")
            )
            page.btn_generate_batch.setText(
                self.texts.get("understanding_generate_batch_tags", "Batch tags")
            )
            page.chunk_detail_title.setText(
                self.texts.get("understanding_chunk_detail_title", "Segment tags")
            )
            if hasattr(page, "generate_title"):
                page.generate_title.setText(
                    self.texts.get(
                        "understanding_step_generate_title_tags",
                        self.texts.get("understanding_step_generate_title", "2. Generate tags"),
                    )
                )
            if hasattr(page, "generate_hint"):
                generate_tip = self.texts.get(
                    "understanding_step_generate_hint_tags",
                    "Tag each segment of the current video.",
                )
                page.generate_hint.setText(generate_tip)
                if hasattr(page, "generate_title"):
                    page.generate_title.setToolTip(generate_tip)
            if hasattr(page, "select_hint"):
                page.select_hint.setText(
                    self.texts.get("understanding_step_select_hint", page.select_hint.text())
                )
            if hasattr(page, "header"):
                page.header.subtitle.hide()
            page.btn_evidence_details.setText(
                self.texts.get("library_evidence_detail", "Evidence history")
            )
            if hasattr(page, "order_workflow_cards"):
                page.order_workflow_cards(recap_first=False)
            if hasattr(page, "dialogue_title"):
                page.dialogue_title.setText(
                    self.texts.get("understanding_step_dialogue_title", "Extract speech")
                )
            if hasattr(page, "export_title"):
                page.export_title.setText(
                    self.texts.get("understanding_step_export_title", "Recap")
                )
            if hasattr(page, "export_hint"):
                export_tip = self.texts.get("understanding_step_export_hint", "")
                page.export_hint.setText(export_tip)
                if hasattr(page, "export_title"):
                    page.export_title.setToolTip(export_tip)

        page.btn_generate_batch.setToolTip(
            self.texts.get(
                "understanding_generate_batch_tip",
                "Queue videos in the current scope that are still missing results for this mode.",
            )
        )
        # Section manuals stay off. Status lines (counts, progress) stay.
        for hint_name in (
            "mode_hint",
            "select_hint",
            "generate_hint",
            "dialogue_hint",
            "export_hint",
            "vlm_prompt_hint",
            "lbl_understanding_hint",
            "recap_prompt_hint",
            "recap_start_hint",
            "recap_review_hint",
            "timeline_hint",
        ):
            hint = getattr(page, hint_name, None)
            if hint is not None:
                hint.setVisible(False)
        if hasattr(page, "header") and hasattr(page.header, "subtitle"):
            page.header.subtitle.setVisible(False)
        sync_top_bar = getattr(self, "_sync_top_bar", None)
        if callable(sync_top_bar):
            sync_top_bar()
        if page.btn_generate_evidence.objectName() != "PrimaryButton":
            page.btn_generate_evidence.setObjectName("PrimaryButton")
            style = page.btn_generate_evidence.style()
            style.unpolish(page.btn_generate_evidence)
            style.polish(page.btn_generate_evidence)
            page.btn_generate_evidence.update()
        if getattr(page, "btn_generate_batch", None) is not None:
            if page.btn_generate_batch.objectName() != "AccentGhostButton":
                page.btn_generate_batch.setObjectName("AccentGhostButton")
                style = page.btn_generate_batch.style()
                style.unpolish(page.btn_generate_batch)
                style.polish(page.btn_generate_batch)
                page.btn_generate_batch.update()
        if getattr(page, "btn_project_tags", None) is not None:
            page.btn_project_tags.setVisible(not is_motion)
            page.btn_project_tags.setText(
                self.texts.get("understanding_project_tags_button", "Sync to search")
            )
            page.btn_project_tags.setToolTip(
                self.texts.get(
                    "understanding_project_tags_tip",
                    "Write generated understanding tags into the search index. Does not run the model.",
                )
            )
            if page.btn_project_tags.objectName() != "SuccessGhostButton":
                page.btn_project_tags.setObjectName("SuccessGhostButton")
                style = page.btn_project_tags.style()
                style.unpolish(page.btn_project_tags)
                style.polish(page.btn_project_tags)
                page.btn_project_tags.update()

        # Tags mode: tagging + sync only. Change mode: ASR + change notes + recap (no sync).
        if hasattr(page, "dialogue_card"):
            page.dialogue_card.setVisible(is_motion)
        if hasattr(page, "export_card"):
            page.export_card.setVisible(is_motion)
        if hasattr(page, "review_card"):
            page.review_card.setVisible(is_motion)
        if hasattr(page, "set_motion_steps_enabled"):
            page.set_motion_steps_enabled(is_motion)
        recap_buttons = (
            "btn_export_recap",
            "btn_recap_step_plan",
            "btn_recap_step_match",
            "btn_recap_step_captions",
            "btn_edit_recap_beats",
            "btn_recap_jianying",
            "btn_recap_fcpxml",
        )
        for name in recap_buttons:
            button = getattr(page, name, None)
            if button is not None:
                button.setVisible(is_motion)
        for bar_name in ("recap_step_bar", "recap_main_bar"):
            bar = getattr(page, bar_name, None)
            if bar is not None:
                bar.setVisible(is_motion)
        self._sync_vlm_prompt_tab_for_mode()
        page.btn_export_video_json.setEnabled(
            (not (getattr(self, "understanding_controller", None) and self.understanding_controller.is_running()))
            and self.current_video_has_exportable_evidence()
        )
        self.sync_recap_export_button()
        if hasattr(self, "refresh_recap_review_panel"):
            self.refresh_recap_review_panel()
        if reload_timeline:
            self.load_understanding_video_timeline()
        elif reload_dialogue:
            self.refresh_understanding_dialogue_step()
        if hasattr(page, "chunk_sample_frames"):
            page.chunk_sample_frames.setVisible(True)

    def _on_understanding_caption_language_changed(self, *_args):
        self._refresh_vlm_prompt_editors_for_language()
        if hasattr(self, "_refresh_recap_prompt_editors_for_language"):
            self._refresh_recap_prompt_editors_for_language()
        self.persist_understanding_job_options()

    def persist_understanding_job_options(self) -> None:
        """Write mode + caption language without requiring Save on the service form."""
        page = self._understanding_config_widgets()
        if page is None:
            return
        if getattr(self, "understanding_controller", None) and self.understanding_controller.is_running():
            return
        try:
            config = load_config()
            understanding = config.get("understanding")
            if not isinstance(understanding, dict):
                understanding = {}
                config["understanding"] = understanding
            remote_vlm = dict(
                understanding.get("remote_vlm") or DEFAULT_CONFIG["understanding"]["remote_vlm"]
            )
            from src.services.understanding_resource_service import (
                finalize_remote_vlm_settings,
                normalize_caption_language,
            )

            remote_vlm["caption_language"] = normalize_caption_language(
                page.input_caption_language.currentData()
            )
            remote_vlm["understanding_mode"] = self.current_understanding_mode()
            self._apply_vlm_prompts_from_page(remote_vlm)
            understanding["remote_vlm"] = finalize_remote_vlm_settings(remote_vlm)
            config["understanding"] = understanding
            save_config(config)
        except Exception as exc:
            from src.app.logging_utils import get_logger

            get_logger("understanding.ui").warning("Failed to persist understanding job options: %s", exc)

    def _populate_understanding_caption_language_options(self, active_language=None):
        page = self._understanding_config_widgets()
        if page is None:
            return
        combo = page.input_caption_language
        active = str(active_language or "zh").strip().lower()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(self.texts.get("understanding_caption_language_zh", "中文"), "zh")
        combo.addItem(self.texts.get("understanding_caption_language_en", "English"), "en")
        index = combo.findData(active if active in {"zh", "en"} else "zh")
        combo.setCurrentIndex(0 if index < 0 else index)
        combo.blockSignals(False)

    def _vlm_provider_mode_label(self, mode: str) -> str:
        if mode == REMOTE_VLM_MODE_CLOUD:
            return self.texts.get("understanding_vlm_provider_mode_cloud", "Cloud API")
        return self.texts.get("understanding_vlm_provider_mode_local", "Local")

    def _vlm_provider_preset_label(self, preset_id: str) -> str:
        key = f"understanding_vlm_provider_preset_{preset_id}"
        defaults = {
            "lm_studio": "LM Studio",
            "ollama": "Ollama",
            "openai": "OpenAI",
            "dashscope": "DashScope (Qwen)",
            "siliconflow": "SiliconFlow",
            REMOTE_VLM_PRESET_CUSTOM: "Custom",
        }
        return self.texts.get(key, defaults.get(preset_id, preset_id))

    def _populate_vlm_provider_mode_options(self, active_mode=None):
        page = self._understanding_config_widgets()
        if page is None:
            return
        combo = page.input_vlm_provider_mode
        active = normalize_remote_vlm_provider_mode(active_mode)
        combo.blockSignals(True)
        combo.clear()
        for mode in (REMOTE_VLM_MODE_LOCAL, REMOTE_VLM_MODE_CLOUD):
            combo.addItem(self._vlm_provider_mode_label(mode), mode)
        index = combo.findData(active)
        combo.setCurrentIndex(0 if index < 0 else index)
        combo.blockSignals(False)

    def _populate_vlm_provider_preset_options(self, mode, active_preset=None):
        page = self._understanding_config_widgets()
        if page is None:
            return
        combo = page.input_vlm_provider_preset
        normalized_mode = normalize_remote_vlm_provider_mode(mode)
        active = str(active_preset or "").strip().lower()
        combo.blockSignals(True)
        combo.clear()
        preset_ids = list_remote_vlm_preset_ids(mode=normalized_mode)
        for preset_id in preset_ids:
            combo.addItem(self._vlm_provider_preset_label(preset_id), preset_id)
        index = combo.findData(active if active in preset_ids else preset_ids[0])
        combo.setCurrentIndex(0 if index < 0 else index)
        combo.blockSignals(False)

    def _sync_vlm_provider_ui(self):
        page = self._understanding_config_widgets()
        if page is None:
            return
        mode = normalize_remote_vlm_provider_mode(page.input_vlm_provider_mode.currentData())
        preset_id = str(page.input_vlm_provider_preset.currentData() or REMOTE_VLM_PRESET_CUSTOM)
        is_cloud = mode == REMOTE_VLM_MODE_CLOUD
        is_custom = preset_id == REMOTE_VLM_PRESET_CUSTOM
        preset_defaults = get_remote_vlm_preset_defaults(preset_id) if not is_custom else {}

        page.label_remote_vlm_api_key.setVisible(is_cloud)
        page.input_remote_vlm_api_key.setVisible(is_cloud)
        page.label_remote_vlm_base_url.setVisible(is_custom)
        page.input_remote_vlm_base_url.setVisible(is_custom)
        page.label_remote_vlm_model.setVisible(True)
        page.input_remote_vlm_model.setVisible(True)

        if preset_defaults.get("base_url") and not is_custom:
            page.input_remote_vlm_base_url.setText(str(preset_defaults.get("base_url") or ""))
        current = str(page.input_remote_vlm_model.text() or "").strip()
        model = current or str(preset_defaults.get("model", "") or "").strip()
        if model and not current:
            page.input_remote_vlm_model.setText(model)
        preset_label = self._vlm_provider_preset_label(preset_id)
        endpoint = str(preset_defaults.get("base_url", "") or page.input_remote_vlm_base_url.text() or "").strip()
        summary = ""
        if model and not is_custom:
            key = (
                "understanding_vlm_preset_model_summary_cloud"
                if is_cloud
                else "understanding_vlm_preset_model_summary_local"
            )
            fallback = (
                "Preset {preset}: {model} via {base_url}. Enter an API Key; change the model id if your account list differs."
                if is_cloud
                else "Preset {preset}: {model} via {base_url}. Load a compatible vision model in your local server."
            )
            summary = self.texts.get(key, fallback).format(
                preset=preset_label, model=model, base_url=endpoint or "—"
            )
        tip = summary or self.texts.get("understanding_vlm_provider_preset_hint", "")
        page.input_vlm_provider_preset.setToolTip(tip)
        page.label_vlm_provider_preset.setToolTip(tip)
        page.hint_vlm_preset_summary.hide()

    def _remember_vlm_ui_selection(self, page):
        if page is None:
            return
        self._vlm_ui_mode = normalize_remote_vlm_provider_mode(page.input_vlm_provider_mode.currentData())
        self._vlm_ui_preset = str(page.input_vlm_provider_preset.currentData() or REMOTE_VLM_PRESET_CUSTOM)

    def _commit_vlm_api_key_draft(self, page):
        if page is None:
            return
        if not hasattr(self, "_remote_vlm_api_keys") or not isinstance(getattr(self, "_remote_vlm_api_keys", None), dict):
            self._remote_vlm_api_keys = {}
        preset_id = getattr(self, "_vlm_ui_preset", None)
        mode = getattr(self, "_vlm_ui_mode", None)
        if not preset_id or not mode:
            self._remember_vlm_ui_selection(page)
            preset_id = self._vlm_ui_preset
            mode = self._vlm_ui_mode
        self._remote_vlm_api_keys = set_remote_vlm_api_key_for_preset(
            self._remote_vlm_api_keys,
            preset_id,
            page.input_remote_vlm_api_key.text(),
            mode=mode,
        )

    def _stash_vlm_api_key_for_active_preset(self, page):
        self._commit_vlm_api_key_draft(page)

    def _load_vlm_api_key_for_preset(self, page, preset_id: str, mode: str):
        if page is None:
            return
        if not hasattr(self, "_remote_vlm_api_keys") or not isinstance(getattr(self, "_remote_vlm_api_keys", None), dict):
            self._remote_vlm_api_keys = {}
        draft = {
            "api_keys": self._remote_vlm_api_keys,
            "provider_preset": preset_id,
            "provider_mode": mode,
        }
        page.input_remote_vlm_api_key.setText(
            get_remote_vlm_api_key_for_preset(draft, preset_id, mode=mode)
        )

    def _resolve_vlm_fields_for_save(self, page):
        provider_mode = normalize_remote_vlm_provider_mode(page.input_vlm_provider_mode.currentData())
        provider_preset = str(page.input_vlm_provider_preset.currentData() or REMOTE_VLM_PRESET_CUSTOM)
        if provider_preset != REMOTE_VLM_PRESET_CUSTOM:
            defaults = get_remote_vlm_preset_defaults(provider_preset)
            base_url = str(defaults.get("base_url", "") or page.input_remote_vlm_base_url.text() or "").strip()
            model = page.input_remote_vlm_model.text().strip() or str(defaults.get("model", "") or "").strip()
        else:
            base_url = page.input_remote_vlm_base_url.text().strip()
            model = page.input_remote_vlm_model.text().strip()
        return provider_mode, provider_preset, base_url, model

    def _build_remote_vlm_draft_from_page(self, page):
        self._stash_vlm_api_key_for_active_preset(page)
        provider_mode, provider_preset, base_url, model = self._resolve_vlm_fields_for_save(page)
        return {
            "provider_mode": provider_mode,
            "provider_preset": provider_preset,
            "base_url": base_url,
            "model": model,
            "api_keys": dict(self._remote_vlm_api_keys),
        }

    def _format_vlm_probe_status(self, probe: dict) -> str:
        probe = dict(probe or {})
        model = str(probe.get("configured_model", "") or "").strip()
        base_url = str(probe.get("base_url", "") or "").strip()
        error_code = str(probe.get("error_code", "") or "").strip()
        if probe.get("chat_probed") and probe.get("reachable") and probe.get("model_available"):
            if probe.get("model_unlisted") or error_code == "model_unlisted":
                return self.texts.get(
                    "understanding_test_llm_chat_unlisted_ok",
                    "Connected. {model} is not in the account catalog, but a chat probe succeeded.",
                ).format(model=model or "?")
            return self.texts.get(
                "understanding_test_llm_chat_ok",
                "Connected. Chat probe succeeded for {model}.",
            ).format(model=model or "?")
        if error_code == "chat_probe_failed":
            hint = str(probe.get("catalog_hint", "") or "").strip()
            extra = f" Catalog sample: {hint}" if hint else ""
            return self.texts.get(
                "understanding_test_llm_chat_failed",
                "API reachable, but this model failed a chat probe. {detail}{extra}",
            ).format(
                detail=str(probe.get("error", "") or probe.get("chat_probe_detail", "") or ""),
                extra=extra,
            )
        if probe.get("asr_probed") and probe.get("reachable") and probe.get("model_available"):
            if probe.get("model_unlisted") or error_code == "model_unlisted":
                return self.texts.get(
                    "understanding_test_asr_probe_unlisted_ok",
                    "Connected. {model} is not in the account catalog, but a speech probe succeeded.",
                ).format(model=model or "?")
            return self.texts.get(
                "understanding_test_asr_probe_ok",
                "Connected. Speech probe succeeded for {model}.",
            ).format(model=model or "?")
        if error_code == "asr_probe_failed":
            hint = str(probe.get("catalog_hint", "") or "").strip()
            extra = f" Catalog sample: {hint}" if hint else ""
            return self.texts.get(
                "understanding_test_asr_probe_failed",
                "API reachable, but this model failed a speech probe. {detail}{extra}",
            ).format(
                detail=str(probe.get("error", "") or probe.get("asr_probe_detail", "") or ""),
                extra=extra,
            )
        if probe.get("vision_probed") and probe.get("reachable") and probe.get("model_available"):
            if probe.get("model_unlisted") or error_code == "model_unlisted":
                return self.texts.get(
                    "understanding_test_vlm_vision_unlisted_ok",
                    "Connected. {model} is not in the account catalog, but a vision probe succeeded.",
                ).format(model=model or "?")
            return self.texts.get(
                "understanding_test_vlm_vision_ok",
                "Connected. Vision probe succeeded for {model}.",
            ).format(model=model or "?")
        if error_code == "vision_probe_failed":
            hint = str(probe.get("catalog_hint", "") or "").strip()
            extra = f" Catalog sample: {hint}" if hint else ""
            return self.texts.get(
                "understanding_test_vlm_vision_failed",
                "API reachable, but this model failed a vision probe (may be text-only or not enabled). {detail}{extra}",
            ).format(
                detail=str(probe.get("error", "") or probe.get("vision_probe_detail", "") or ""),
                extra=extra,
            )
        if probe.get("model_unlisted") or error_code == "model_unlisted":
            available = [str(item) for item in (probe.get("available_models") or []) if str(item).strip()]
            sample = ", ".join(available[:8])
            if len(available) > 8:
                sample = f"{sample} (+{len(available) - 8})"
            return self.texts.get(
                "understanding_test_vlm_model_unlisted",
                "Connected. {model} is not in the provider catalog; requests still use this name. Catalog sample: {samples}",
            ).format(
                model=model or "?",
                samples=sample or self.texts.get("understanding_test_vlm_no_models", "none"),
            )
        if probe.get("reachable") and probe.get("model_available"):
            if base_url:
                return self.texts.get(
                    "understanding_test_connection_success_with_endpoint",
                    "Connected. Model {model} is available at {base_url}.",
                ).format(model=model or "?", base_url=base_url)
            return self.texts.get(
                "understanding_test_vlm_success",
                "Connection OK. Model {model} is available.",
            ).format(model=model or "?")
        if error_code == "cloud_api_key_required":
            return self.texts.get(
                "understanding_test_vlm_api_key_required",
                "Enter an API Key before testing a cloud provider.",
            )
        if error_code == "auth_failed":
            return self.texts.get(
                "understanding_test_vlm_auth_failed",
                "API Key invalid or unauthorized.",
            )
        if error_code == "model_not_found":
            available = [str(item) for item in (probe.get("available_models") or []) if str(item).strip()]
            sample = ", ".join(available[:8])
            if len(available) > 8:
                sample = f"{sample} (+{len(available) - 8})"
            return self.texts.get(
                "understanding_test_vlm_model_missing",
                "Connected, but model {model} is not in your account list. Available: {samples}",
            ).format(model=model or "?", samples=sample or self.texts.get("understanding_test_vlm_no_models", "none"))
        if error_code == "timeout":
            return self.texts.get(
                "understanding_test_vlm_timeout",
                "Connection timed out: {error}",
            ).format(error=str(probe.get("error", "") or "timeout"))
        return self.texts.get(
            "understanding_test_vlm_failed",
            "Connection failed: {error}",
        ).format(error=str(probe.get("error", "") or "unknown error"))

    def _probe_status_state(self, probe: dict) -> str:
        probe = dict(probe or {})
        for capability in ("chat_probed", "asr_probed", "vision_probed"):
            if probe.get(capability) and probe.get("reachable") and probe.get("model_available"):
                return "ok" if not probe.get("model_unlisted") else "warn"
        if probe.get("model_unlisted") or str(probe.get("error_code", "") or "").strip() == "model_unlisted":
            return "warn"
        if probe.get("reachable") and probe.get("model_available"):
            return "ok"
        error_code = str(probe.get("error_code", "") or "").strip()
        if error_code in {
            "cloud_api_key_required",
            "model_not_found",
            "vision_probe_failed",
            "chat_probe_failed",
            "asr_probe_failed",
        }:
            return "warn"
        return "error"

    def test_understanding_service_connection(self):
        dialog = getattr(self, "understanding_services_dialog", None)
        nav_id = ""
        if dialog is not None and getattr(dialog, "current_nav_id", None):
            nav_id = str(dialog.current_nav_id() or "")
        if nav_id == "llm":
            self.test_understanding_llm_connection()
            return
        if nav_id == "asr":
            self.test_understanding_asr_connection()
            return
        self.test_understanding_vlm_connection()

    def test_understanding_vlm_connection(self):
        dialog = getattr(self, "understanding_services_dialog", None)
        if dialog is not None and getattr(dialog, "current_nav_id", None):
            nav_id = str(dialog.current_nav_id() or "")
            if nav_id == "llm":
                self.test_understanding_llm_connection()
                return
            if nav_id == "asr":
                self.test_understanding_asr_connection()
                return
        page = self._understanding_config_widgets()
        if page is None:
            return
        if getattr(self, "understanding_controller", None) and self.understanding_controller.is_running():
            return
        if getattr(self, "_vlm_connection_test_worker", None) is not None:
            return

        draft = self._build_remote_vlm_draft_from_page(page)
        hint = getattr(page, "hint_understanding_status", None)
        from ui.widgets.understanding_form_common import set_status_hint

        set_status_hint(
            hint,
            self.texts.get("understanding_test_vlm_testing", "Testing description service…"),
            state="neutral",
        )

        worker = RemoteVlmConnectionTestWorker(draft, timeout_sec=22.0, parent=self)
        self._vlm_connection_test_worker = worker
        page.btn_test_vlm_connection.setEnabled(False)

        def _finish(active_worker=worker):
            if getattr(self, "_vlm_connection_test_worker", None) is active_worker:
                self._vlm_connection_test_worker = None
            page.btn_test_vlm_connection.setEnabled(True)
            try:
                active_worker.deleteLater()
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_understanding_settings.py:661")
                pass

        worker.result_ready.connect(
            lambda probe, active_page=page, active_hint=hint: self._finish_vlm_connection_test(probe, active_page, active_hint)
        )
        worker.error_signal.connect(
            lambda message, active_page=page, active_hint=hint: self._fail_vlm_connection_test(message, active_page, active_hint)
        )
        worker.finished.connect(_finish)
        worker.start()

    def _finish_vlm_connection_test(self, probe, page, hint):
        from src.services.understanding_resource_service import pick_available_vlm_model
        from ui.widgets.understanding_form_common import set_status_hint

        probe = dict(probe or {})
        self._cached_vlm_connection_probe = probe
        typed = str(page.input_remote_vlm_model.text() or "").strip()
        live = str(probe.get("configured_model") or "").strip()
        if probe.get("reachable") and live and typed and live != typed:
            page.input_remote_vlm_model.setText(live)
            self._sync_vlm_provider_ui()
            message = self.texts.get(
                "understanding_test_vlm_model_replaced",
                "Connected. {old} is retired; the model name is now {model}. Save to keep it.",
            ).format(old=typed, model=live)
            set_status_hint(hint, message, state="warn")
            self.refresh_understanding_settings_status()
            self.show_info_dialog(
                self.texts.get("understanding_test_vlm_title", "Connection test"),
                message,
                kind="warning",
            )
            return
        if probe.get("reachable") and not probe.get("model_available"):
            suggested = pick_available_vlm_model(typed or live, probe.get("available_models") or [])
            current = typed or live
            if suggested and suggested != current:
                page.input_remote_vlm_model.setText(suggested)
                self._sync_vlm_provider_ui()
                message = self.texts.get(
                    "understanding_test_llm_model_switched",
                    "Connected. {old} is not on this account; filled in {model}. Save, then test again.",
                ).format(old=current or "?", model=suggested)
                set_status_hint(hint, message, state="warn")
                self.refresh_understanding_settings_status()
                self.show_info_dialog(
                    self.texts.get("understanding_test_vlm_title", "Connection test"),
                    message,
                    kind="warning",
                )
                return
        message = self._format_vlm_probe_status(probe)
        set_status_hint(hint, message, state=self._probe_status_state(probe))
        if live and probe.get("reachable"):
            page.input_remote_vlm_model.setText(live)
            self._sync_vlm_provider_ui()
        self.refresh_understanding_settings_status()
        unlisted = bool(probe.get("model_unlisted")) or str(probe.get("error_code") or "") == "model_unlisted"
        vision_ok = bool(probe.get("vision_probed")) and probe.get("reachable") and probe.get("model_available")
        if vision_ok or (probe.get("reachable") and probe.get("model_available") and not unlisted):
            self.show_info_dialog(
                self.texts.get("understanding_test_vlm_title", "Connection test"),
                message,
                kind="success" if vision_ok and not unlisted else "warning" if unlisted else "success",
            )
        elif unlisted:
            self.show_info_dialog(
                self.texts.get("understanding_test_vlm_title", "Connection test"),
                message,
                kind="warning",
            )
        elif probe.get("error_code") != "cloud_api_key_required":
            self.show_error_dialog(message)

    def _fail_vlm_connection_test(self, message, page, hint):
        from ui.widgets.understanding_form_common import set_status_hint

        text = self.texts.get(
            "understanding_test_vlm_failed",
            "Connection failed: {error}",
        ).format(error=str(message or "unknown error"))
        self._cached_vlm_connection_probe = {
            "reachable": False,
            "model_available": False,
            "error": str(message or "unknown error"),
        }
        set_status_hint(hint, text, state="error")
        self.refresh_understanding_settings_status()
        self.show_error_dialog(text)

    def _clear_cached_vlm_connection_probe(self):
        self._cached_vlm_connection_probe = None

    def _apply_vlm_provider_preset(self, preset_id: str):
        page = self._understanding_config_widgets()
        if page is None:
            return
        preset_id = str(preset_id or "").strip().lower()
        mode = normalize_remote_vlm_provider_mode(page.input_vlm_provider_mode.currentData())
        if preset_id == REMOTE_VLM_PRESET_CUSTOM:
            self._sync_vlm_provider_ui()
            self._load_vlm_api_key_for_preset(page, preset_id, mode)
            return
        defaults = get_remote_vlm_preset_defaults(preset_id)
        if not defaults:
            self._sync_vlm_provider_ui()
            self._load_vlm_api_key_for_preset(page, preset_id, mode)
            return
        page.input_remote_vlm_base_url.setText(defaults.get("base_url", ""))
        page.input_remote_vlm_model.setText(defaults.get("model", ""))
        self._sync_vlm_provider_ui()
        if mode == REMOTE_VLM_MODE_CLOUD:
            self._load_vlm_api_key_for_preset(page, preset_id, mode)
        else:
            page.input_remote_vlm_api_key.setText("")

    def _on_vlm_provider_mode_changed(self, _index=None):
        page = self._understanding_config_widgets()
        if page is None:
            return
        self._commit_vlm_api_key_draft(page)
        self._clear_cached_vlm_connection_probe()
        mode = normalize_remote_vlm_provider_mode(page.input_vlm_provider_mode.currentData())
        default_preset = "openai" if mode == REMOTE_VLM_MODE_CLOUD else "lm_studio"
        self._populate_vlm_provider_preset_options(mode, default_preset)
        self._apply_vlm_provider_preset(default_preset)
        self._remember_vlm_ui_selection(page)

    def _on_vlm_provider_preset_changed(self, _index=None):
        page = self._understanding_config_widgets()
        if page is None:
            return
        self._commit_vlm_api_key_draft(page)
        preset_id = str(page.input_vlm_provider_preset.currentData() or REMOTE_VLM_PRESET_CUSTOM)
        self._apply_vlm_provider_preset(preset_id)
        self._remember_vlm_ui_selection(page)

    def save_understanding_settings(self):
        if not self._ensure_startup_migration_idle("feature_understanding"):
            return
        if getattr(self, "understanding_controller", None) and self.understanding_controller.is_running():
            return
        page = self._understanding_config_widgets()
        if page is None:
            return
        try:
            config = load_config()
            understanding = config.get("understanding")
            if not isinstance(understanding, dict):
                understanding = {}
                config["understanding"] = understanding
            remote_vlm = dict(understanding.get("remote_vlm") or DEFAULT_CONFIG["understanding"]["remote_vlm"])
            self._stash_vlm_api_key_for_active_preset(page)
            provider_mode, provider_preset, base_url, model = self._resolve_vlm_fields_for_save(page)
            remote_vlm["provider_mode"] = provider_mode
            remote_vlm["provider_preset"] = provider_preset
            remote_vlm["base_url"] = base_url
            remote_vlm["model"] = model
            remote_vlm["api_keys"] = dict(self._remote_vlm_api_keys)
            from src.services.understanding_resource_service import (
                finalize_remote_vlm_settings,
                normalize_caption_language,
            )

            language = normalize_caption_language(page.input_caption_language.currentData())
            remote_vlm["caption_language"] = language
            remote_vlm["understanding_mode"] = self.current_understanding_mode()
            self._apply_vlm_prompts_from_page(remote_vlm)
            remote_vlm["concurrency"] = int(page.input_caption_concurrency.value())
            understanding["remote_vlm"] = finalize_remote_vlm_settings(remote_vlm)
            self._commit_llm_settings_to_understanding(understanding)
            self._commit_asr_settings_to_understanding(understanding)
            config["understanding"] = understanding
            save_config(config)
            self._clear_cached_vlm_connection_probe()
            self._invalidate_understanding_status_cache()
            self.refresh_understanding_page_fast(install_bootstrap=True)
            message = self.texts.get("understanding_config_saved", "Understanding settings saved.")
            page.lbl_status.setText(message)
            self.show_info_dialog(self.texts.get("success_title", "Success"), message, kind="success")
        except Exception as exc:
            self.show_error_dialog(self.texts.get("understanding_config_save_failed", "Failed to save settings."), exc)

    def set_understanding_config_enabled(self, enabled: bool):
        page = self._understanding_config_widgets()
        if page is None:
            return
        page.input_vlm_provider_mode.setEnabled(enabled)
        page.input_vlm_provider_preset.setEnabled(enabled)
        page.input_remote_vlm_base_url.setEnabled(enabled)
        page.input_remote_vlm_api_key.setEnabled(enabled)
        page.input_remote_vlm_model.setEnabled(enabled)
        page.input_caption_language.setEnabled(enabled)
        if hasattr(page, "input_understanding_mode"):
            page.input_understanding_mode.setEnabled(enabled)
        page.input_caption_concurrency.setEnabled(enabled)
        page.btn_test_vlm_connection.setEnabled(enabled)
        page.btn_save_config.setEnabled(enabled)
        understanding_page = getattr(self, "understanding_page", None)
        if understanding_page is not None:
            if hasattr(understanding_page, "vlm_prompt_tabs"):
                understanding_page.vlm_prompt_tabs.setEnabled(enabled)
            if hasattr(understanding_page, "btn_reset_custom_prompts"):
                understanding_page.btn_reset_custom_prompts.setEnabled(enabled)
            for name in (
                "input_custom_caption_prompt",
                "input_custom_motion_prompt",
            ):
                editor = getattr(understanding_page, name, None)
                if editor is not None:
                    editor.setEnabled(enabled)
        form = self._llm_form() if hasattr(self, "_llm_form") else None
        if form is not None:
            form.input_llm_provider_mode.setEnabled(enabled)
            form.input_llm_provider_preset.setEnabled(enabled)
            form.input_remote_llm_base_url.setEnabled(enabled)
            form.input_remote_llm_api_key.setEnabled(enabled)
            form.input_remote_llm_model.setEnabled(enabled)
        asr_form = self._asr_form() if hasattr(self, "_asr_form") else None
        if asr_form is not None:
            asr_form.input_asr_provider_mode.setEnabled(enabled)
            asr_form.input_asr_provider_preset.setEnabled(enabled)
            asr_form.input_remote_asr_base_url.setEnabled(enabled)
            asr_form.input_remote_asr_api_key.setEnabled(enabled)
            asr_form.input_remote_asr_model.setEnabled(enabled)

    def _vlm_prompt_getter_pairs(self):
        from src.services.understanding_resource_service import (
            get_motion_prompt_for_language,
            get_tag_prompt_for_language,
        )

        page = getattr(self, "understanding_page", None)
        if page is None:
            return ()
        return (
            (getattr(page, "input_custom_caption_prompt", None), get_tag_prompt_for_language),
            (getattr(page, "input_custom_motion_prompt", None), get_motion_prompt_for_language),
        )

    def _vlm_prompt_language(self) -> str:
        from src.services.understanding_resource_service import normalize_caption_language

        page = getattr(self, "understanding_page", None)
        if page is None:
            return "zh"
        return normalize_caption_language(page.input_caption_language.currentData())

    @staticmethod
    def _prompt_overrides_builtin(text: str, getter) -> bool:
        """True only when the editor holds a real override (not empty / not equal to builtins)."""
        current = str(text or "").strip()
        if not current:
            return False
        for lang in ("zh", "en"):
            if current == str(getter(lang) or "").strip():
                return False
        return True

    def _apply_vlm_prompts_from_page(self, remote_vlm: dict) -> None:
        """Persist overrides only. Matching code defaults → leave empty so code updates keep working."""
        page = getattr(self, "understanding_page", None)
        if page is None or not hasattr(page, "input_custom_caption_prompt"):
            return
        pairs = self._vlm_prompt_getter_pairs()
        if len(pairs) < 2:
            return
        tag_editor, tag_getter = pairs[0]
        motion_editor, motion_getter = pairs[1]
        tag_raw = str(tag_editor.toPlainText() or "").strip() if tag_editor is not None else ""
        motion_raw = str(motion_editor.toPlainText() or "").strip() if motion_editor is not None else ""
        tag = tag_raw if self._prompt_overrides_builtin(tag_raw, tag_getter) else ""
        motion = motion_raw if self._prompt_overrides_builtin(motion_raw, motion_getter) else ""
        remote_vlm["custom_tag_prompt"] = tag
        remote_vlm["custom_caption_prompt"] = tag
        remote_vlm["custom_motion_prompt"] = motion
        remote_vlm["use_custom_prompts"] = bool(tag or motion)

    def _load_vlm_prompt_editors(self, remote_vlm: dict) -> None:
        """Show effective prompt: saved override if any, else current code default."""
        language = self._vlm_prompt_language()
        use_custom = bool(remote_vlm.get("use_custom_prompts"))
        saved = (
            str(remote_vlm.get("custom_tag_prompt") or remote_vlm.get("custom_caption_prompt", "") or "").strip(),
            str(remote_vlm.get("custom_motion_prompt", "") or "").strip(),
        )
        for (editor, getter), text in zip(self._vlm_prompt_getter_pairs(), saved):
            if editor is None:
                continue
            if use_custom and self._prompt_overrides_builtin(text, getter):
                editor.setPlainText(text)
            else:
                editor.setPlainText(getter(language))

    def _refresh_vlm_prompt_editors_for_language(self) -> None:
        language = self._vlm_prompt_language()
        for editor, getter in self._vlm_prompt_getter_pairs():
            if editor is None:
                continue
            current = str(editor.toPlainText() or "").strip()
            # Switch language only when still on a builtin (or empty)—don't clobber real overrides.
            if not self._prompt_overrides_builtin(current, getter):
                editor.setPlainText(getter(language))

    def _sync_vlm_prompt_tab_for_mode(self) -> None:
        page = getattr(self, "understanding_page", None)
        tabs = getattr(page, "vlm_prompt_tabs", None) if page is not None else None
        if tabs is None:
            return
        from src.services.understanding_resource_service import UNDERSTANDING_MODE_MOTION

        # Tabs: 0 = tag, 1 = motion — only the active mode's prompt is shown.
        index = 1 if self.current_understanding_mode() == UNDERSTANDING_MODE_MOTION else 0
        index = min(index, max(tabs.count() - 1, 0))
        for i in range(tabs.count()):
            tabs.setTabVisible(i, i == index)
        tabs.setCurrentIndex(index)
        if hasattr(page, "vlm_prompt_label"):
            if index == 1:
                page.vlm_prompt_label.setText(
                    self.texts.get("understanding_custom_motion_prompt_label", "Visual understanding prompt")
                )
            else:
                page.vlm_prompt_label.setText(
                    self.texts.get("understanding_custom_caption_prompt_label", "Tag prompt")
                )
        if hasattr(page, "vlm_prompt_hint") and page.vlm_prompt_hint.isVisible():
            page.vlm_prompt_hint.setText(
                self.texts.get(
                    "understanding_vlm_prompt_hint_simple",
                    "Editable. Restore = built-in from code. Unchanged text is not saved as custom.",
                )
            )

    def _on_reset_custom_prompts_clicked(self):
        page = getattr(self, "understanding_page", None)
        if page is None or not hasattr(page, "vlm_prompt_tabs"):
            return
        index = int(page.vlm_prompt_tabs.currentIndex())
        pairs = self._vlm_prompt_getter_pairs()
        if index < 0 or index >= len(pairs):
            index = 0
        editor, getter = pairs[index]
        if editor is not None:
            editor.setPlainText(getter(self._vlm_prompt_language()))

    def open_understanding_settings(self):
        self.switch_page("understanding")
        page = getattr(self, "understanding_page", None)
        if page is not None and hasattr(page, "set_workflow_step"):
            page.set_workflow_step(0)

    def _remote_vlm_status_line(self, status=None) -> str:
        cached_probe = getattr(self, "_cached_vlm_connection_probe", None)
        if isinstance(cached_probe, dict) and cached_probe:
            if cached_probe.get("reachable") and cached_probe.get("model_available"):
                return self.texts.get(
                    "understanding_settings_remote_vlm_ready",
                    "Description service connected: {model}",
                ).format(
                    model=str(
                        cached_probe.get("configured_model", "") or cached_probe.get("model", "") or ""
                    )
                )
            return self._format_vlm_probe_status(cached_probe)

        remote_vlm = dict((status or {}).get("remote_vlm") or {})
        if remote_vlm.get("skipped"):
            return self.texts.get(
                "understanding_settings_remote_vlm_test_hint",
                "Description service: click Test connection to verify.",
            )
        if remote_vlm.get("reachable") and remote_vlm.get("model_available"):
            return self.texts.get(
                "understanding_settings_remote_vlm_ready",
                "Description service connected: {model}",
            ).format(model=str(remote_vlm.get("configured_model", "") or remote_vlm.get("model", "") or ""))
        if remote_vlm.get("reachable") and str(remote_vlm.get("error_code", "") or "") == "model_not_found":
            return self._format_vlm_probe_status(remote_vlm)
        if remote_vlm and not remote_vlm.get("skipped"):
            return self.texts.get(
                "understanding_settings_remote_vlm_not_ready",
                "Description service not ready: {error}",
            ).format(error=str(remote_vlm.get("error", "") or "unreachable"))
        return ""

    def refresh_understanding_settings_status(self, status=None, *, probe_remote: bool = False):
        page = self._understanding_config_widgets()
        if page is None:
            return
        hint = getattr(page, "hint_understanding_status", None)
        if hint is None:
            return
        if status is None:
            status = self.fetch_understanding_resource_status(
                probe_remote=probe_remote,
                install_bootstrap=probe_remote,
                use_cache=not probe_remote,
            )
        remote_line = self._remote_vlm_status_line(status)
        test_hint = self.texts.get(
            "understanding_settings_remote_vlm_test_hint",
            "Description service: click Test connection to verify.",
        )
        if remote_line == test_hint:
            remote_line = ""

        if status.get("understanding_ready"):
            ready = self.texts.get(
                "understanding_settings_ready",
                "Description service is ready.",
            )
            hint.setToolTip(ready)
            hint.setText(remote_line)
            hint.setVisible(bool(remote_line))
            return
        missing = ", ".join(status.get("missing_components") or [])
        profile_error = str(status.get("profile_error", "") or "").strip()
        detail = profile_error or missing or self.texts.get("understanding_not_ready", "Not ready")
        base = self.texts.get("understanding_settings_not_ready", "Missing: {missing}").format(missing=detail)
        lines = [line for line in (base, remote_line) if line]
        hint.setToolTip("")
        hint.setText("\n".join(lines))
        hint.setVisible(bool(lines))

