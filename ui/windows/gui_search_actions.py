"""Search, mobile bridge, and result-open actions for the main window."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QFileDialog

from src.app.config import DEFAULT_CONFIG, load_config, save_config
from src.services.query_text_service import prepare_text_query
from src.utils import open_in_explorer
from src.web.display_qr import build_qr_pixmap
from ui.controllers.mobile_bridge_controller import MobileBridgeController
from ui.controllers.search_controller import SearchController
from ui.dialogs import MobileBridgeDialog, SkipEdgesDialog
from ui.widgets.styles import repolish_widget


class SearchActionsGuiMixin:
    """Runs a search from the current query tab and opens result files.

    Mixed into ``ui.windows.search.SearchGuiMixin``.
    """

    def _on_search_button_clicked(self):
        # While a search runs, the primary button is a stop switch.
        if self.search_controller.is_search_running():
            self.search_controller.stop_search()
            return
        self.start_search()

    def start_search(self):
        if not self._ensure_startup_migration_idle("feature_search"):
            return

        active_tab = self._search_active_tab()
        # Subtitle keyword search uses the global transcript store — no CLIP model.
        if active_tab == self.SEARCH_TAB_DIALOGUE:
            dialogue_query = self.search_page.search_panel.dialogue_query()
            if not dialogue_query:
                self.search_page.lbl_status.setText(
                    self.texts.get("search_empty_dialogue", self.texts["empty_query"])
                )
                return
            self._run_dialogue_search(dialogue_query)
            return

        # VLM tag search uses the evidence_tags projection — no CLIP model.
        if active_tab == self.SEARCH_TAB_TAGS:
            terms = []
            if hasattr(self.search_page.search_panel, "tag_search_terms"):
                terms = self.search_page.search_panel.tag_search_terms()
            else:
                tags_query = self.search_page.search_panel.tags_query()
                if tags_query:
                    terms = [tags_query]
            if not terms:
                self.search_page.lbl_status.setText(
                    self.texts.get("search_empty_tags", self.texts["empty_query"])
                )
                return
            self._run_tag_search(required_tags=terms)
            return

        if not self.check_runtime_resources():
            self.search_page.lbl_status.setText(self.texts["model_features_disabled"])
            return

        if active_tab == self.SEARCH_TAB_GALLERY:
            self._start_gallery_search()
            return

        if active_tab == self.SEARCH_TAB_COMPOSE:
            self._start_compose_search()
            return

        text_query = self.search_page.search_panel.text_query()
        if active_tab == self.SEARCH_TAB_TEXT:
            self._run_text_search(text_query)
            return

        if not self.current_img_path:
            self.search_page.lbl_status.setText(self.texts.get("search_empty_image", self.texts["empty_query"]))
            return
        self._run_image_search(self.current_img_path)

    def _run_text_search(self, raw_query, *, sync_ui=True):
        if not getattr(self, "_runtime_warmup_ready", False):
            self.ensure_runtime_warmup(lambda: self._run_text_search(raw_query, sync_ui=sync_ui))
            return False
        query_info = prepare_text_query(str(raw_query or ""))
        query = str(query_info["normalized"] or "").strip()
        if not query:
            if self.search_controller.replay_anchor():
                if sync_ui:
                    self.switch_page("search")
                    self._set_search_query_tab(self.SEARCH_TAB_TEXT)
                return True
            self.search_page.lbl_status.setText(self.texts.get("search_empty_text", self.texts["empty_query"]))
            return False
        if query_info["too_short"]:
            self.search_page.lbl_status.setText(self.texts["query_too_short"])
            return False
        if query_info["generic"] and sync_ui:
            self.show_info_dialog(
                self.texts["query_generic_title"],
                self.texts["query_generic_hint"],
                kind="info",
            )
        if not self._validate_search_scope():
            self.search_page.lbl_status.setText(self.texts.get("search_scope_none_selected", ""))
            return False

        if self.search_controller.try_narrow_condition(query):
            if sync_ui:
                self.switch_page("search")
                self._set_search_query_tab(self.SEARCH_TAB_TEXT)
            return True

        if sync_ui:
            self.switch_page("search")
            self._set_search_query_tab(self.SEARCH_TAB_TEXT)
            self.search_page.search_panel.set_text_query(query)

        from src.services.search_scope import resolve_default_active_search_scope

        scope_video_paths, scope_library_paths = resolve_default_active_search_scope()
        search_precision_mode = self._resolve_search_precision_mode(
            is_text=True,
            has_image=False,
        )
        self.search_controller.start_search(
            query,
            True,
            scope_library_paths=scope_library_paths,
            scope_video_paths=scope_video_paths,
            search_mode=self._resolve_effective_search_mode(
                is_text=True,
                has_image=False,
                search_precision_mode=search_precision_mode,
            ),
            search_precision_mode=search_precision_mode,
            min_score=self._slider_search_min_score(),
        )
        return True

    def _run_dialogue_search(self, raw_query, *, sync_ui=True):
        query = str(raw_query or "").strip()
        if not query:
            self.search_page.lbl_status.setText(
                self.texts.get("search_empty_dialogue", self.texts["empty_query"])
            )
            return False
        # Switch to the subtitle tab before scope validation so dialogue scope is used.
        if sync_ui:
            self.switch_page("search")
            self._set_search_query_tab(self.SEARCH_TAB_DIALOGUE)
            self.search_page.search_panel.set_dialogue_query(query)
        if not self._validate_search_scope():
            self.search_page.lbl_status.setText(self.texts.get("search_scope_none_selected", ""))
            return False

        from src.services.search_scope import resolve_default_active_dialogue_search_scope

        scope_video_paths, scope_library_paths = resolve_default_active_dialogue_search_scope()
        match_mode = "exact"
        if hasattr(self, "_dialogue_match_mode_from_ui"):
            match_mode = self._dialogue_match_mode_from_ui()
        self.search_controller.start_search(
            query,
            True,
            scope_library_paths=scope_library_paths,
            scope_video_paths=scope_video_paths,
            search_kind="dialogue",
            search_mode=match_mode,
            min_score=self._slider_search_min_score(),
        )
        return True

    def _run_tag_search(self, raw_query=None, *, sync_ui=True, required_tags=None):
        terms = [
            str(t).strip()
            for t in (required_tags or [])
            if str(t or "").strip()
        ]
        if not terms:
            query = str(raw_query or "").strip()
            if query:
                terms = [p.strip() for p in query.split(" · ") if p.strip()] if " · " in query else [query]
        if not terms and hasattr(self, "search_page") and hasattr(
            self.search_page.search_panel, "tag_search_terms"
        ):
            terms = self.search_page.search_panel.tag_search_terms()
        if not terms:
            self.search_page.lbl_status.setText(
                self.texts.get("search_empty_tags", self.texts["empty_query"])
            )
            return False
        display = " · ".join(terms)
        if sync_ui:
            self.switch_page("search")
            self._set_search_query_tab(self.SEARCH_TAB_TAGS)
            # Avoid wiping chips when the panel already holds the same terms.
            current = []
            if hasattr(self.search_page.search_panel, "tag_search_terms"):
                current = self.search_page.search_panel.tag_search_terms()
            if [t.casefold() for t in current] != [t.casefold() for t in terms]:
                self.search_page.search_panel.set_tags_query(display)
        if not self._validate_search_scope():
            self.search_page.lbl_status.setText(self.texts.get("search_scope_none_selected", ""))
            return False

        scope_video_paths, scope_library_paths = None, None
        if hasattr(self, "_resolve_active_tag_search_scope"):
            scope_video_paths, scope_library_paths = self._resolve_active_tag_search_scope()
        match_mode = "exact"
        if hasattr(self, "_dialogue_match_mode_from_ui"):
            match_mode = self._dialogue_match_mode_from_ui()
        self.search_controller.start_search(
            display,
            True,
            scope_library_paths=scope_library_paths,
            scope_video_paths=scope_video_paths,
            search_kind="tags",
            search_mode=match_mode,
            required_tags=terms,
        )
        return True

    def _run_image_search(self, image_path, *, sync_ui=True):
        """Execute the PC image-tab search path for a concrete image file."""
        if not getattr(self, "_runtime_warmup_ready", False):
            self.ensure_runtime_warmup(lambda: self._run_image_search(image_path, sync_ui=sync_ui))
            return False
        path = str(image_path or "").strip()
        if not path:
            self.search_page.lbl_status.setText(self.texts.get("search_empty_image", self.texts["empty_query"]))
            return False
        if not self._validate_search_scope():
            self.search_page.lbl_status.setText(self.texts.get("search_scope_none_selected", ""))
            return False

        if sync_ui:
            self.switch_page("search")
            self._set_image_query(path, clear_text=False)
        elif not self.current_img_path:
            self.current_img_path = path
        if not self.current_img_path:
            return False

        from src.services.search_scope import resolve_default_active_search_scope

        scope_video_paths, scope_library_paths = resolve_default_active_search_scope()
        search_precision_mode = self._resolve_search_precision_mode(
            is_text=False,
            has_image=True,
        )
        self.search_controller.start_search(
            path,
            False,
            scope_library_paths=scope_library_paths,
            scope_video_paths=scope_video_paths,
            search_mode=self._resolve_effective_search_mode(
                is_text=False,
                has_image=True,
                search_precision_mode=search_precision_mode,
            ),
            search_precision_mode=search_precision_mode,
            video_discovery_enabled=self.resolve_video_discovery_enabled(
                is_text=False,
                has_image=True,
            ),
            min_score=self._slider_search_min_score(),
        )
        return True

    def _run_compose_search_with_inputs(
        self,
        raw_query,
        image_paths,
        fusion=None,
        *,
        sync_ui=True,
    ):
        if not getattr(self, "_runtime_warmup_ready", False):
            self.ensure_runtime_warmup(
                lambda: self._run_compose_search_with_inputs(
                    raw_query, image_paths, fusion, sync_ui=sync_ui
                )
            )
            return False
        from src.services.search_preset_service import build_compose_search_plan
        from src.services.search_scope import resolve_default_active_search_scope

        query = str(raw_query or "").strip()
        paths = [str(path or "").strip() for path in (image_paths or []) if str(path or "").strip()]
        if not query and not paths:
            self.search_page.lbl_status.setText(
                self.texts.get("search_compose_empty", self.texts["empty_query"])
            )
            return False
        if query:
            try:
                query_info = prepare_text_query(query)
            except Exception:
                query_info = {"normalized": query, "too_short": False, "generic": False, "changed": False}
            if query_info.get("too_short"):
                self.search_page.lbl_status.setText(self.texts["query_too_short"])
                return False
            if query_info.get("generic") and sync_ui:
                self.show_info_dialog(
                    self.texts["query_generic_title"],
                    self.texts["query_generic_hint"],
                    kind="info",
                )
            query = str(query_info.get("normalized") or query).strip()
        if not self._validate_search_scope():
            self.search_page.lbl_status.setText(self.texts.get("search_scope_none_selected", ""))
            return False

        effective_fusion = fusion
        if sync_ui:
            self.switch_page("search")
            compose_form = self.search_page.search_panel.compose_form
            self._set_search_query_tab(self.SEARCH_TAB_COMPOSE)
            compose_form.clear()
            if query:
                compose_form.input_description.setPlainText(query)
            for image_path in paths:
                compose_form.add_image(image_path)
            if effective_fusion is None:
                effective_fusion = compose_form.current_fusion()
            self._refresh_search_panel_state()
        try:
            plan = build_compose_search_plan(
                query=query,
                source_image_paths=paths,
                fusion=effective_fusion,
            )
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui.py:1857')
            self.show_error_dialog(self.texts["search_failed"], exc)
            return False

        scope_video_paths, scope_library_paths = resolve_default_active_search_scope()
        # Compose keeps only frame/chunk granularity — no deep search / video discovery.
        if hasattr(self, "_text_search_mode_from_ui"):
            compose_mode = self._text_search_mode_from_ui()
        else:
            compose_mode = "frame"
        self.search_controller.start_search(
            plan["query_data"],
            plan["is_text"],
            scope_library_paths=scope_library_paths,
            scope_video_paths=scope_video_paths,
            query_vector=None,
            search_mode=compose_mode,
            search_kind="compose",
            top_k=plan.get("top_k"),
            min_score=self._slider_search_min_score(),
            search_precision_mode="fast",
            pixel_query_data=plan.get("pixel_query_data"),
            video_discovery_enabled=False,
            compose_text=query,
            compose_image_paths=paths,
            compose_fusion=effective_fusion,
        )
        return True

    def _ensure_mobile_search_ready(self) -> bool:
        if not self._ensure_startup_migration_idle("feature_search"):
            return False
        if not self.check_runtime_resources():
            self.search_page.lbl_status.setText(self.texts["model_features_disabled"])
            return False
        return True

    def _apply_mobile_search_modes(self, data: dict) -> None:
        """Sync desktop search mode widgets from a mobile request before running search."""
        image_mode = str(data.get("image_search_mode") or "").strip().lower()
        if image_mode and hasattr(self, "_set_image_search_mode_ui"):
            self._set_image_search_mode_ui(image_mode)
            if hasattr(self, "_save_image_search_mode"):
                self._save_image_search_mode()
        text_mode = str(data.get("search_mode") or "").strip().lower()
        if text_mode in {"frame", "chunk"} and hasattr(self.search_page, "search_mode"):
            combo = self.search_page.search_mode
            index = combo.findData(text_mode)
            if index >= 0 and combo.currentIndex() != index:
                combo.blockSignals(True)
                combo.setCurrentIndex(index)
                combo.blockSignals(False)
                if hasattr(self, "_save_search_mode"):
                    self._save_search_mode()
        dialogue_mode = str(data.get("dialogue_search_mode") or "").strip().lower()
        if dialogue_mode in {"exact", "fuzzy", "tolerant", "approx"}:
            combo = getattr(self.search_page, "dialogue_search_mode", None)
            if combo is not None:
                target = "fuzzy" if dialogue_mode in {"fuzzy", "tolerant", "approx"} else "exact"
                index = combo.findData(target)
                if index >= 0 and combo.currentIndex() != index:
                    combo.blockSignals(True)
                    combo.setCurrentIndex(index)
                    combo.blockSignals(False)

    def accept_mobile_search_request(self, payload) -> dict:
        """Run a phone→PC search on the UI thread. Returns ``{ok, error?}`` for the bridge."""
        data = dict(payload or {})
        kind = str(data.get("search_kind") or "image").strip().lower()
        # Subtitle search uses the OCR transcript store and does not need CLIP.
        if kind == "dialogue":
            if not self._ensure_startup_migration_idle("feature_search"):
                return {"ok": False, "error": "startup_migration_busy"}
            self._apply_mobile_search_modes(data)
            self.search_page.lbl_status.setText(self.texts["mobile_bridge_received"])
            self._run_dialogue_search(str(data.get("query") or ""), sync_ui=True)
            return {"ok": True}
        if not self._ensure_mobile_search_ready():
            return {"ok": False, "error": "search_not_ready"}
        self._apply_mobile_search_modes(data)
        self.search_page.lbl_status.setText(self.texts["mobile_bridge_received"])
        if kind == "text":
            self._run_text_search(str(data.get("query") or ""), sync_ui=True)
            return {"ok": True}
        if kind == "compose":
            image_paths = [str(path or "").strip() for path in (data.get("image_paths") or []) if str(path or "").strip()]
            if not image_paths:
                single = str(data.get("image_path") or "").strip()
                if single:
                    image_paths = [single]
            self._run_compose_search_with_inputs(
                str(data.get("query") or ""),
                image_paths,
                data.get("fusion"),
                sync_ui=True,
            )
            return {"ok": True}
        image_paths = [str(path or "").strip() for path in (data.get("image_paths") or []) if str(path or "").strip()]
        image_path = image_paths[0] if image_paths else str(data.get("image_path") or "").strip()
        self._run_image_search(image_path, sync_ui=True)
        return {"ok": True}

    def _handle_mobile_search_requested(self, payload):
        # Kept for any direct signal connections; bridge uses accept_mobile_search_request.
        return self.accept_mobile_search_request(payload)

    def _start_gallery_search(self):
        if not getattr(self, "_runtime_warmup_ready", False):
            self.ensure_runtime_warmup(self._start_gallery_search)
            return
        form = self.search_page.search_panel.gallery_form
        if not form.has_content():
            self.search_page.lbl_status.setText(
                self.texts.get("gallery_empty_query", self.texts["empty_query"])
            )
            return
        try:
            query = form.normalized_query()
        except ValueError:
            self.search_page.lbl_status.setText(self.texts["query_too_short"])
            return
        paths = form.image_paths()
        if not query and not paths:
            self.search_page.lbl_status.setText(
                self.texts.get("gallery_empty_query", self.texts["empty_query"])
            )
            return
        self.switch_page("search")
        self.image_gallery_controller.start_composed_search(
            query,
            paths,
            form.current_fusion(),
            self.search_page.search_panel.score_threshold("compose"),
        )

    def _start_compose_search(self):
        if not getattr(self, "_runtime_warmup_ready", False):
            self.ensure_runtime_warmup(self._start_compose_search)
            return
        compose_form = self.search_page.search_panel.compose_form
        if not compose_form.has_content():
            self.search_page.lbl_status.setText(
                self.texts.get("search_compose_empty", self.texts["empty_query"])
            )
            return
        try:
            query = compose_form.normalized_query()
        except ValueError:
            self.search_page.lbl_status.setText(self.texts["query_too_short"])
            return
        self.switch_page("search")
        self._run_compose_search_with_inputs(
            query,
            compose_form.image_paths(),
            compose_form.current_fusion(),
            sync_ui=False,
        )

    def save_compose_as_preset(self):
        from PySide6.QtWidgets import QInputDialog

        from src.services.search_preset_service import create_preset

        if self._search_active_tab() != self.SEARCH_TAB_COMPOSE:
            return
        compose_form = self.search_page.search_panel.compose_form
        if not compose_form.has_content():
            self.search_page.lbl_status.setText(
                self.texts.get("search_presets_save_empty", self.texts["empty_query"])
            )
            return
        try:
            query = compose_form.normalized_query()
        except ValueError:
            self.search_page.lbl_status.setText(self.texts["query_too_short"])
            return
        image_paths = compose_form.image_paths()
        if not query and not image_paths:
            self.search_page.lbl_status.setText(
                self.texts.get("search_presets_save_empty", self.texts["empty_query"])
            )
            return

        default_name = query[:24] if query else self.texts.get("search_presets_default_image_name", "Preset")
        if not default_name:
            default_name = self.texts.get("search_compose_default_name", "组合搜索")
        name, ok = QInputDialog.getText(
            self,
            self.texts.get("search_compose_save_name_title", self.texts.get("search_presets_save_title", "")),
            self.texts.get("search_presets_save_prompt", "Preset name"),
            text=default_name,
        )
        if not ok:
            return
        name = str(name or "").strip()
        if not name:
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get("search_presets_name_required", ""),
                kind="warning",
            )
            return
        try:
            payload = {
                "name": name,
                "query": query,
                "source_image_paths": list(image_paths),
            }
            fusion = compose_form.current_fusion()
            if fusion is not None:
                payload["fusion"] = fusion
            create_preset(**payload)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui.py:2034')
            self.show_error_dialog(self.texts.get("search_presets_save_failed", ""), exc)
            return
        self.refresh_search_presets_ui()
        self.search_page.lbl_status.setText(self.texts.get("search_presets_save_done", ""))

    def start_in_video_deep_search(
        self,
        video_path: str,
        preview_sec: float | None = None,
        anchor_score: float | None = None,
    ):
        """Re-run image search inside one video with deep (moment) pipeline."""
        if not self._ensure_startup_migration_idle("feature_search"):
            return
        if not self.check_runtime_resources():
            self.search_page.lbl_status.setText(self.texts["model_features_disabled"])
            return
        if not getattr(self, "_runtime_warmup_ready", False):
            self.ensure_runtime_warmup(
                lambda: self.start_in_video_deep_search(
                    video_path, preview_sec=preview_sec, anchor_score=anchor_score
                )
            )
            return
        image_path = str(getattr(self, "current_img_path", "") or "").strip()
        if not image_path:
            self.search_page.lbl_status.setText(self.texts.get("search_in_video_requires_image", ""))
            return
        target = str(video_path or "").strip()
        if not target:
            return
        if self.search_controller.is_search_running():
            self.search_page.lbl_status.setText(self.texts.get("search_busy", self.texts["searching"]))
            return

        from src.services.search_service import compute_locate_score_margin

        coarse_results = list(getattr(self.search_controller, "_last_coarse_results", []) or [])
        score_margin = compute_locate_score_margin(anchor_score, coarse_results)

        self.switch_page("search")
        self.search_page.lbl_status.setText(self.texts.get("search_in_video_running", self.texts["searching"]))
        self.search_controller.start_search(
            image_path,
            False,
            scope_video_paths=[target],
            scope_library_paths=None,
            search_mode="frame",
            search_precision_mode="precise",
            preview_anchor_sec=preview_sec,
            locate_anchor_score=anchor_score,
            locate_score_margin=score_margin,
        )

    def toggle_mobile_bridge(self):
        try:
            url = self.mobile_bridge_controller.toggle()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui.py:2092')
            self.show_error_dialog(self.texts["mobile_bridge_start_failed"], exc)
            return

        if url:
            self.search_page.lbl_status.setText(self.texts["mobile_bridge_running"])
            self.show_mobile_bridge_qr()
        else:
            self.search_page.lbl_status.setText(self.texts["mobile_bridge_stopped"])
        self._update_mobile_bridge_controls()

    def show_mobile_bridge_qr(self):
        if not self.mobile_bridge_controller.is_running():
            return
        url = self.mobile_bridge_controller.get_access_url()
        MobileBridgeDialog(
            url=url,
            parent=self,
            is_dark=self.is_dark_mode,
            language=self.language,
            qr_pixmap=build_qr_pixmap(url),
        ).exec()

    def _handle_mobile_bridge_status_changed(self, _state):
        self._update_mobile_bridge_controls()

    def _update_mobile_bridge_controls(self):
        is_running = hasattr(self, "mobile_bridge_controller") and self.mobile_bridge_controller.is_running()
        toggle = self.settings_page.btn_mobile_toggle
        qr = self.settings_page.btn_mobile_qr
        toggle.blockSignals(True)
        toggle.setChecked(is_running)
        toggle.blockSignals(False)
        toggle.setProperty("bridgeState", "on" if is_running else "off")
        repolish_widget(toggle)
        toggle.update()
        toggle.setText(self._mobile_bridge_toggle_text(is_running))
        toggle.setToolTip(
            self.texts["mobile_bridge_stop"] if is_running else self.texts["mobile_bridge_start"]
        )
        qr.setEnabled(is_running)
        repolish_widget(qr)
        qr.update()

    def _mobile_bridge_toggle_text(self, is_running, texts=None):
        t = texts or self.texts
        return t.get("mobile_bridge_toggle_on" if is_running else "mobile_bridge_toggle_off", "ON" if is_running else "OFF")

    def _save_search_mode(self):
        try:
            config = load_config()
            search_mode = str(self.search_page.search_mode.currentData() or DEFAULT_CONFIG["search_mode"])
            config["search_mode"] = search_mode
            save_config(config)
        except Exception as exc:
            self.show_error_dialog(self.texts["settings_save_failed"], exc)

    def _save_text_search_enhance(self):
        try:
            config = load_config()
            combo = getattr(self.search_page, "text_search_enhance", None)
            enabled = bool(combo.currentData()) if combo is not None else False
            config["text_search_enhance_enabled"] = enabled
            save_config(config)
        except Exception as exc:
            self.show_error_dialog(self.texts["settings_save_failed"], exc)

    def _on_result_grouping_changed(self, _index: int = 0) -> None:
        try:
            combo = getattr(self.search_page, "result_grouping", None)
            if combo is None:
                return
            choice = str(combo.currentData() or "standard").strip().lower()
            config = load_config()
            config["search_result_grouping_enabled"] = choice != "off"
            if choice in {"loose", "standard", "strict"}:
                config["search_result_grouping_sensitivity"] = choice
            save_config(config)
            if hasattr(self, "_refresh_search_filter_summary"):
                self._refresh_search_filter_summary()
            controller = getattr(self, "search_controller", None)
            if controller is not None and getattr(controller, "_source_hits", None):
                controller.rebuild_grouped_results(pin_top=False)
        except Exception as exc:
            self.show_error_dialog(self.texts["settings_save_failed"], exc)

    def _save_image_search_mode(self):
        try:
            config = load_config()
            image_mode = str(
                self.search_page.image_search_mode.currentData() or DEFAULT_CONFIG["image_search_mode"]
            ).strip().lower()
            if image_mode not in self.IMAGE_SEARCH_MODES:
                image_mode = str(DEFAULT_CONFIG["image_search_mode"])
            config["image_search_mode"] = image_mode
            config["search_video_discovery_enabled"] = image_mode == "video_discovery"
            save_config(config)
        except Exception as exc:
            self.show_error_dialog(self.texts["settings_save_failed"], exc)

    def refresh_skip_edges_summary(self) -> None:
        from src.services.search_edge_filter import (
            get_search_skip_ranges_text,
            resolve_skip_edges_chrome,
        )
        from src.services.team_mode_service import get_team_mode

        texts = getattr(self, "texts", {}) or {}
        try:
            ranges_text = get_search_skip_ranges_text()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui.py:2222")
            ranges_text = ""
        team_mode = get_team_mode()
        chrome = resolve_skip_edges_chrome(
            team_mode=team_mode,
            ranges_text=ranges_text,
            texts=texts,
        )
        btn = getattr(self.search_page, "btn_skip_edges", None)
        if btn is not None:
            btn.setEnabled(bool(chrome["enabled"]))
            btn.setCursor(
                Qt.CursorShape.PointingHandCursor
                if chrome["enabled"]
                else Qt.CursorShape.ArrowCursor
            )
            if hasattr(btn, "set_display_text"):
                btn.set_display_text(str(chrome["summary"]), tooltip=str(chrome["tooltip"]))
        label = getattr(self.search_page, "skip_edges_label", None)
        if label is not None:
            label.setToolTip(str(chrome["tooltip"]) if team_mode in {"client", "server"} else "")
        panel = getattr(self.search_page, "search_panel", None)
        if panel is not None and hasattr(panel, "relayout_inline_fields"):
            panel.relayout_inline_fields()
        if hasattr(self, "_refresh_search_filter_summary"):
            self._refresh_search_filter_summary()

    def open_skip_edges_dialog(self) -> None:
        from src.services.team_mode_service import is_team_client_mode

        if is_team_client_mode():
            return
        from src.services.search_edge_filter import get_search_skip_ranges_text

        try:
            ranges_text = get_search_skip_ranges_text()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui.py:2258")
            ranges_text = ""
        dialog = SkipEdgesDialog(
            parent=self,
            is_dark=self.is_dark_mode,
            language=self.language,
            ranges_text=ranges_text,
        )
        if not dialog.exec():
            return
        try:
            config = load_config()
            next_ranges = dialog.ranges_text()
            config["search_skip_ranges"] = next_ranges
            config["search_skip_edges_enabled"] = bool(next_ranges)
            config["search_skip_intro_sec"] = 0
            config["search_skip_outro_sec"] = 0
            save_config(config)
            self.refresh_skip_edges_summary()
        except Exception as exc:
            self.show_error_dialog(self.texts["settings_save_failed"], exc)

    def clear_image_query(self):
        """Remove only the image query. Text, tags, and results stay."""
        self.current_img_path = None
        self.search_page.img_label.clear()
        self.search_page.img_label.setText(self.texts["image_drop_hint"])
        try:
            self._refresh_search_panel_state()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui.py:2287")
            pass

    def clear_all_content(self):
        self.current_img_path = None
        self.search_page.search_panel.clear_text_query()
        self.search_page.search_panel.clear_dialogue_query()
        self.search_page.search_panel.clear_tags_query()
        self.search_page.search_panel.compose_form.clear()
        gallery_form = getattr(self.search_page.search_panel, "gallery_form", None)
        if gallery_form is not None:
            gallery_form.clear()
        controller = getattr(self, "image_gallery_controller", None)
        if controller is not None:
            controller.clear_results()
        self.search_page.img_label.clear()
        self.search_page.img_label.setText(self.texts["image_drop_hint"])
        self.search_controller.clear_results()
        self.preview_controller.stop_preview()
        if hasattr(self, "_reset_preview_chrome"):
            self._reset_preview_chrome()
        self._update_preview_action_button_styles()
        try:
            self._refresh_search_panel_state()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui.py:2305")
            # Safe after removing all CLIP models (fallback profile may have empty asset dirs).
            pass
        self.search_page.lbl_status.setText(self.texts["ready"])

    def open_result_in_explorer(self, path):
        target = str(path or "").strip()
        if not target:
            return
        from src.services.team_mode_service import is_team_client_mode

        if target.lower().startswith(("http://", "https://")) or is_team_client_mode():
            self._open_team_result_in_browser(target)
            return
        open_in_explorer(target)

    def _open_team_result_in_browser(self, path_or_url: str) -> None:
        """Open the shared file itself. Directory listings are off, so a folder shows the hint."""
        import webbrowser

        from src.app.config import load_config
        from src.services.team_client_search import resolve_team_file_play_url
        from src.services.team_media_map import share_file_url
        from src.services.team_mode_service import (
            get_active_media_base_url,
            get_active_media_mounts,
            is_team_client_mode,
        )

        text = str(path_or_url or "").strip()
        browse_url = ""
        if is_team_client_mode():
            try:
                cfg = load_config()
                browse_url = resolve_team_file_play_url(
                    text,
                    server_url=str(cfg.get("team_server_url") or ""),
                    api_port_default=int(cfg.get("team_api_port", 8765) or 8765),
                )
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_search_actions.py:open_team_result")
                browse_url = ""
        if not browse_url:
            browse_url = share_file_url(
                text,
                get_active_media_mounts(),
                media_base_url=get_active_media_base_url(),
            )
        if not browse_url:
            self.show_info_dialog(
                self.texts.get("info_title", self.texts.get("success_title", "Info")),
                self.texts.get(
                    "library_team_open_remote_hint",
                    "共享库文件在服务机上，用户机无法直接打开本地文件夹。请用搜索结果预览播放。",
                ),
                kind="info",
            )
            return
        try:
            webbrowser.open(browse_url)
        except Exception as exc:
            self.show_error_dialog(self.texts.get("error_title", "Error"), exc)

    def upload_file(self):
        path, _ = QFileDialog.getOpenFileName(self, self.texts["select_image"], "", self.texts["image_filter"])
        if path:
            self._set_image_query(path, clear_text=True)
    def upload_file_path(self, path):
        if self._search_active_tab() == self.SEARCH_TAB_COMPOSE:
            self.search_page.search_panel.compose_form.add_image(path)
            self.switch_page("search")
            self._set_search_query_tab(self.SEARCH_TAB_COMPOSE)
            self._refresh_search_panel_state()
            return
        if self._search_active_tab() == self.SEARCH_TAB_GALLERY:
            self.search_page.search_panel.gallery_form.add_image(path)
            self.switch_page("search")
            self._set_search_query_tab(self.SEARCH_TAB_GALLERY)
            self._refresh_search_panel_state()
            return
        self._set_image_query(path, clear_text=False)
        self.switch_page("search")
    def _set_image_query(self, path, clear_text):
        from src.core.image_io import pixmap_from_image_path

        self._set_search_query_tab(self.SEARCH_TAB_IMAGE)
        self.current_img_path = path
        pixmap = pixmap_from_image_path(path, 420, 280)
        if pixmap.isNull():
            self.search_page.lbl_status.setText(self.texts["image_load_failed"])
            return
        self.search_page.img_label.setPixmap(pixmap)
        self.search_page.img_label.set_path(path)
        if clear_text:
            self.search_page.search_panel.clear_text_query()
        self.search_page.lbl_status.setText(self.texts["image_loaded"])
        self._refresh_search_panel_state()

    def _try_paste_clipboard_image(self) -> bool:
        """If the clipboard holds an image (or image file), load it into image/compose search."""
        from src.services.clipboard_image_service import resolve_clipboard_image_path

        clipboard = QApplication.clipboard()
        mime = clipboard.mimeData() if clipboard is not None else None
        # Only steal Ctrl+V when clipboard actually carries image bits or an image file URL.
        # Plain text paste in dialogue/text fields must keep working.
        has_image = bool(mime and mime.hasImage())
        has_image_file = False
        if mime and mime.hasUrls():
            from src.services.clipboard_image_service import is_image_file_path

            for url in mime.urls() or []:
                if is_image_file_path(str(url.toLocalFile() or "")):
                    has_image_file = True
                    break
        if not has_image and not has_image_file:
            return False

        path = resolve_clipboard_image_path(clipboard)
        if not path:
            return False
        self.upload_file_path(path)
        return True

    def _wire_search_page(self):
        """Connect the search page controls."""
        self.search_page.btn_search.clicked.connect(self._on_search_button_clicked)
        if hasattr(self.search_page, "result_view"):
            self.search_page.result_view.example_clicked.connect(self._run_search_example)
        self.search_page.btn_save_preset.clicked.connect(self.save_compose_as_preset)
        self.search_page.btn_clear.clicked.connect(self.clear_all_content)
        self.search_page._results_view_group.idClicked.connect(self._on_results_view_mode_clicked)
        self.search_page.search_scope_select.editor_requested.connect(self.open_search_scope_editor)
        self.search_page.btn_skip_edges.editor_requested.connect(self.open_skip_edges_dialog)
        self.settings_page.btn_mobile_toggle.clicked.connect(self.toggle_mobile_bridge)
        self.settings_page.btn_mobile_qr.clicked.connect(self.show_mobile_bridge_qr)
        self.search_page.btn_export_tasks.clicked.connect(self.show_preview_export_tasks)
        self.search_page.btn_preview_export_tasks.clicked.connect(self.show_preview_export_tasks)
        self.search_page.search_mode.currentIndexChanged.connect(self._on_search_mode_changed)
        if hasattr(self.search_page, "text_search_enhance"):
            self.search_page.text_search_enhance.currentIndexChanged.connect(
                self._on_text_search_enhance_changed
            )
        self.search_page.image_search_mode.currentIndexChanged.connect(self._on_image_search_mode_changed)
        self.search_page.score_input.valueChanged.connect(self._on_search_score_threshold_changed)
        self.search_page.score_input.sliderReleased.connect(
            lambda: self._on_search_score_threshold_changed(self.search_page.score_input.value())
        )
        if hasattr(self.search_page, "result_grouping"):
            self.search_page.result_grouping.currentIndexChanged.connect(self._on_result_grouping_changed)
        self._load_search_score_thresholds()
        if hasattr(self.search_page, "dialogue_search_mode"):
            self.search_page.dialogue_search_mode.currentIndexChanged.connect(
                self._on_dialogue_search_mode_changed
            )
        # Do not rebuild scope/library details on every keystroke.
        self.search_page.text_search.textChanged.connect(
            lambda *_: self._refresh_search_panel_state(refresh_scope=False)
        )
        if hasattr(self.search_page.search_panel, "tags_form"):
            panel = self.search_page.search_panel
            panel.tags_form.filter_changed.connect(self._on_tags_query_changed)
            panel.tags_form.selection_changed.connect(self._on_tag_selection_changed)
            panel.tags_form.activate_search.connect(self._on_tag_search_activate)
            panel.tag_suggest_chosen.connect(self._on_tag_suggest_chosen)
        elif hasattr(self.search_page.search_panel, "tags_search"):
            tags_edit = self.search_page.search_panel.tags_search
            tags_edit.textChanged.connect(self._on_tags_query_changed)
        self.search_page.search_query_tabs.currentChanged.connect(self._on_search_query_tab_changed)
        self.search_page.img_label.mousePressEvent = lambda e: self.upload_file()
        if hasattr(self.search_page.img_label, "image_clear_requested"):
            self.search_page.img_label.image_clear_requested.connect(self.clear_image_query)
        self._init_search_scope_state()

    def _bind_search_session(self):
        """Create the search controller and restore the search chrome."""
        self.search_controller = SearchController(self)
        bar = getattr(self.search_page, "condition_bar", None)
        if bar is not None:
            bar.remove_requested.connect(self.search_controller.remove_condition)
            bar.override_requested.connect(self.search_controller.set_condition_layer_tau)
            bar.global_tau_changed.connect(self.search_controller.set_condition_global_tau)
            bar.restore_requested.connect(self.search_controller.restore_condition_defaults)
            bar.relax_requested.connect(self.search_controller.relax_condition)
        self.search_page.search_collapsed_changed.connect(self._on_search_card_collapsed)
        self.search_page.preview_collapsed_changed.connect(self._on_preview_card_collapsed)
        self.search_page.results_scale_settled.connect(self._on_results_display_scale_settled)
        self._apply_results_view_mode_from_config()
        self._apply_search_chrome_from_config()
        self._init_search_presets_ui()
        self._init_shot_list_ui()

    def _bind_mobile_bridge(self):
        """Create the phone-upload bridge."""
        self.mobile_bridge_controller = MobileBridgeController(self)
        self.mobile_bridge_controller.status_changed.connect(self._handle_mobile_bridge_status_changed)

    def _accept_search_file_drag(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def _drop_search_file(self, event):
        urls = event.mimeData().urls()
        if urls:
            dropped_path = urls[0].toLocalFile()
            self.upload_file_path(dropped_path)

    def _consume_pasted_image(self, event) -> bool:
        """Load a pasted image into search and mark the key event handled."""
        if event.type() != QEvent.Type.KeyPress:
            return False
        from PySide6.QtGui import QKeySequence

        return bool(event.matches(QKeySequence.StandardKey.Paste) and self._try_paste_clipboard_image())
