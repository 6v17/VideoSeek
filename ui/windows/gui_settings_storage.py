"""Move a data root, a model directory, or a whole PC library."""

import os

from PySide6.QtCore import QEventLoop
from PySide6.QtWidgets import QApplication, QFileDialog

from src.app.config import DEFAULT_CONFIG, get_configured_data_root, load_config, save_config
from src.services.storage_service import (
    cleanup_old_data_root as cleanup_old_data_root_service,
    cleanup_old_model_dir as cleanup_old_model_dir_service,
)
from src.storage.config_store import get_effective_model_dir
from src.utils import sync_model_dir_to_config
from ui.dialogs.busy_progress import AppBusyDialog
from ui.threading_utils import shutdown_thread
from ui.workers import PcMigrateWorker, StorageRootMigrateWorker


class SettingsStorageMixin:
    """Browses paths and moves data, models, and a PC migrate bundle.

    Mixed into ``ui.windows.settings.SettingsGuiMixin``.
    """

    def normalize_requested_data_root(self, raw_value):
        value = str(raw_value or "").strip()
        if not value:
            value = DEFAULT_CONFIG["data_root"]
        return os.path.normpath(os.path.abspath(os.path.expanduser(value)))

    def _run_storage_root_migration(self, kind: str, target_root: str):
        """Run data/model migrate on a worker thread with a modal progress dialog."""
        kind_key = str(kind or "").strip().lower()
        if kind_key == "model":
            title = self.texts.get("model_root_move_progress_title", self.texts.get("migrate_model_root", "模型搬家"))
            label = self.texts.get("model_root_move_progress_label", "正在复制模型文件，请稍候…")
        else:
            title = self.texts.get("data_root_move_progress_title", self.texts.get("browse_data_root", "数据搬家"))
            label = self.texts.get("data_root_move_progress_label", "正在复制数据文件，请稍候…")

        dialog = AppBusyDialog(
            self,
            title=title,
            label=label,
            maximum=100,
            minimum_width=460,
        )
        dialog.setValue(0)
        dialog.show()
        QApplication.processEvents()

        worker = StorageRootMigrateWorker(kind_key, target_root)
        loop = QEventLoop()
        box = {"result": None, "error": None}

        def _on_progress(value, text):
            dialog.setValue(max(0, min(100, int(value))))
            message = str(text or "").strip()
            if message:
                dialog.setLabelText(message)

        def _on_finished(payload):
            box["result"] = dict(payload or {})
            dialog.setValue(100)
            loop.quit()

        def _on_error(message):
            box["error"] = str(message or "").strip() or "migration failed"
            loop.quit()

        worker.progress_signal.connect(_on_progress)
        worker.finished_signal.connect(_on_finished)
        worker.error_signal.connect(_on_error)
        worker.start()
        loop.exec()
        shutdown_thread(worker)
        dialog.close()
        if box["error"]:
            raise RuntimeError(box["error"])
        return box["result"] or {}

    def _migrate_data_root_if_needed(self, current_data_root, requested_data_root):
        if os.path.normcase(requested_data_root) == os.path.normcase(current_data_root):
            return None
        confirmed = self.show_confirm_dialog(
            self.texts["confirm_title"],
            self.texts["data_root_move_confirm"].format(path=requested_data_root),
        )
        if not confirmed:
            self.settings_page.lbl_status.setText(self.texts["settings_hint"])
            return False
        return self._run_storage_root_migration("data", requested_data_root)

    def _build_data_root_migration_message(self, migration_result, fallback_new_path):
        result = dict(migration_result or {})
        old_path = str(result.get("old_data_root", "") or "").strip()
        new_path = str(result.get("new_data_root", "") or "").strip() or str(fallback_new_path or "").strip()
        mode = str(result.get("transfer_mode", "") or "").strip().lower()
        if mode == "move":
            template = self.texts.get("data_root_move_success_moved_detail", "") or self.texts.get(
                "data_root_move_success_detail", ""
            )
        elif mode == "copy":
            template = self.texts.get("data_root_move_success_copied_detail", "") or self.texts.get(
                "data_root_move_success_detail", ""
            )
        else:
            template = self.texts.get("data_root_move_success_detail", "")
        if old_path and new_path and template:
            return template.format(old_path=old_path, new_path=new_path)
        return self.texts["data_root_move_success"].format(path=new_path or fallback_new_path)

    def offer_cleanup_old_after_storage_migrate(self, kind: str, migration_result):
        """After a cross-volume copy, ask once whether to delete the leftover old tree."""
        result = dict(migration_result or {})
        if not result.get("migrated") or not result.get("old_remaining"):
            return
        kind_key = str(kind or "").strip().lower()
        config = load_config()
        try:
            if kind_key == "model":
                old_path = str(result.get("old_model_dir", "") or "").strip()
                if not old_path or not os.path.exists(old_path):
                    return
                prompt = self.texts.get("model_root_move_delete_old_confirm", "").format(path=old_path)
                if not prompt or not self.show_confirm_dialog(self.texts["confirm_title"], prompt, kind="warning"):
                    self.refresh_pending_cleanup_actions(config)
                    return
                active = get_effective_model_dir(config=config)
                cleanup_result = cleanup_old_model_dir_service(old_path, active_model_dir=active)
                config.pop("pending_cleanup_model_dir", None)
                save_config(config)
                self.refresh_pending_cleanup_actions(config)
                if cleanup_result.get("cleaned"):
                    message = self.texts["cleanup_old_model_dir_done"].format(
                        path=cleanup_result.get("old_model_dir", old_path)
                    )
                    self.settings_page.lbl_status.setText(message)
                    self.show_info_dialog(self.texts["success_title"], message, kind="success")
                return

            old_path = str(result.get("old_data_root", "") or "").strip()
            if not old_path:
                return
            old_data_dir = str(result.get("old_data_dir", "") or "").strip()
            if old_data_dir and not os.path.exists(old_data_dir):
                return
            prompt = self.texts.get("data_root_move_delete_old_confirm", "").format(path=old_path)
            if not prompt or not self.show_confirm_dialog(self.texts["confirm_title"], prompt, kind="warning"):
                self.refresh_pending_cleanup_actions(config)
                return
            active_root = get_configured_data_root(config)
            cleanup_result = cleanup_old_data_root_service(old_path, active_data_root=active_root)
            config.pop("pending_cleanup_data_root", None)
            save_config(config)
            self.refresh_pending_cleanup_actions(config)
            if cleanup_result.get("cleaned"):
                message = self.texts["cleanup_old_data_root_done"].format(
                    path=cleanup_result.get("old_data_dir", old_path)
                )
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["success_title"], message, kind="success")
        except Exception as exc:
            key = "cleanup_old_model_dir_failed" if kind_key == "model" else "cleanup_old_data_root_failed"
            self.show_error_dialog(self.texts.get(key, key), exc)

    def _browse_data_root(self):
        current_path = self.normalize_requested_data_root(self.settings_page.input_data_root.text())
        selected_path = QFileDialog.getExistingDirectory(
            self,
            self.texts["browse_folder"],
            current_path,
        )
        if not selected_path:
            return
        self.settings_page.input_data_root.setText(os.path.normpath(selected_path))

    def _get_pending_cleanup_data_root(self, config=None):
        current_config = dict(config or load_config())
        pending_root = str(current_config.get("pending_cleanup_data_root", "") or "").strip()
        if not pending_root:
            return ""
        pending_root = self.normalize_requested_data_root(pending_root)
        active_root = get_configured_data_root(current_config)
        if os.path.normcase(pending_root) == os.path.normcase(active_root):
            return ""
        return pending_root

    def _refresh_pending_cleanup_action(self, config=None):
        pending_root = self._get_pending_cleanup_data_root(config)
        self.settings_page.btn_cleanup_old_data_root.setVisible(bool(pending_root))
        if pending_root:
            self.settings_page.btn_cleanup_old_data_root.setToolTip(
                self.texts["cleanup_old_data_root_pending"].format(path=pending_root)
            )
        else:
            self.settings_page.btn_cleanup_old_data_root.setToolTip("")
        return pending_root

    def _get_pending_cleanup_model_dir(self, config=None):
        current_config = dict(config or load_config())
        pending = str(current_config.get("pending_cleanup_model_dir", "") or "").strip()
        if not pending:
            return ""
        pending = os.path.normpath(os.path.abspath(os.path.expanduser(pending)))
        try:
            active = get_effective_model_dir(config=current_config)
        except Exception:
            return pending
        active_norm = os.path.normpath(os.path.abspath(os.path.expanduser(str(active or "").strip())))
        if pending and active_norm and os.path.normcase(pending) == os.path.normcase(active_norm):
            return ""
        return pending

    def _refresh_pending_cleanup_model_action(self, config=None):
        pending_path = self._get_pending_cleanup_model_dir(config)
        self.settings_page.btn_cleanup_old_model_dir.setVisible(bool(pending_path))
        if pending_path:
            self.settings_page.btn_cleanup_old_model_dir.setToolTip(
                self.texts["cleanup_old_model_dir_pending"].format(path=pending_path)
            )
        else:
            self.settings_page.btn_cleanup_old_model_dir.setToolTip("")
        return pending_path

    def refresh_pending_cleanup_actions(self, config=None):
        self._refresh_pending_cleanup_action(config)
        self._refresh_pending_cleanup_model_action(config)

    def cleanup_old_data_root(self):
        config = load_config()
        current_data_root = get_configured_data_root(config)
        target_root = self._get_pending_cleanup_data_root(config)
        try:
            if not target_root:
                message = self.texts["cleanup_old_data_root_unavailable"]
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
                self.refresh_pending_cleanup_actions(config)
                return

            if os.path.normcase(target_root) == os.path.normcase(current_data_root):
                message = self.texts["cleanup_old_data_root_active_error"].format(path=target_root)
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
                return

            if not self.show_confirm_dialog(
                self.texts["confirm_title"],
                self.texts["cleanup_old_data_root_confirm"].format(path=target_root),
                kind="warning",
            ):
                self.settings_page.lbl_status.setText(self.texts["settings_hint"])
                return

            if not self.show_confirm_dialog(
                self.texts["confirm_title"],
                self.texts["cleanup_old_data_root_confirm_again"].format(
                    path=target_root,
                    active_path=current_data_root,
                ),
                kind="warning",
            ):
                self.settings_page.lbl_status.setText(self.texts["settings_hint"])
                return

            result = cleanup_old_data_root_service(target_root, active_data_root=current_data_root)
            config.pop("pending_cleanup_data_root", None)
            save_config(config)
            self.refresh_pending_cleanup_actions(config)
            if result.get("cleaned"):
                message = self.texts["cleanup_old_data_root_done"].format(path=result.get("old_data_dir", target_root))
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["success_title"], message, kind="success")
                return

            message = self.texts["cleanup_old_data_root_missing"].format(path=result.get("old_data_dir", target_root))
            self.settings_page.lbl_status.setText(message)
            self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
        except Exception as exc:
            self.show_error_dialog(self.texts["cleanup_old_data_root_failed"], exc)

    def cleanup_old_model_dir(self):
        config = load_config()
        target_dir = self._get_pending_cleanup_model_dir(config)
        try:
            active_dir = get_effective_model_dir(config=config)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_settings.py:1595')
            self.show_error_dialog(self.texts["cleanup_old_model_dir_failed"], exc)
            return
        try:
            if not target_dir:
                message = self.texts["cleanup_old_model_dir_unavailable"]
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
                self.refresh_pending_cleanup_actions(config)
                return

            if os.path.normcase(target_dir) == os.path.normcase(os.path.normpath(active_dir)):
                message = self.texts["cleanup_old_model_dir_active_error"].format(path=target_dir)
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
                return

            if not self.show_confirm_dialog(
                self.texts["confirm_title"],
                self.texts["cleanup_old_model_dir_confirm"].format(path=target_dir),
                kind="warning",
            ):
                self.settings_page.lbl_status.setText(self.texts["settings_hint"])
                return

            if not self.show_confirm_dialog(
                self.texts["confirm_title"],
                self.texts["cleanup_old_model_dir_confirm_again"].format(
                    path=target_dir,
                    active_path=active_dir,
                ),
                kind="warning",
            ):
                self.settings_page.lbl_status.setText(self.texts["settings_hint"])
                return

            result = cleanup_old_model_dir_service(target_dir, active_model_dir=active_dir)
            config.pop("pending_cleanup_model_dir", None)
            save_config(config)
            self.refresh_pending_cleanup_actions(config)
            if result.get("cleaned"):
                message = self.texts["cleanup_old_model_dir_done"].format(
                    path=result.get("old_model_dir", target_dir)
                )
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["success_title"], message, kind="success")
                return

            message = self.texts["cleanup_old_model_dir_missing"].format(
                path=result.get("old_model_dir", target_dir)
            )
            self.settings_page.lbl_status.setText(message)
            self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
        except Exception as exc:
            self.show_error_dialog(self.texts["cleanup_old_model_dir_failed"], exc)

    def _browse_ffmpeg_path(self):
        current_path = self.settings_page.input_ffmpeg_path.text().strip()
        initial_dir = os.path.dirname(current_path) if current_path else ""
        selected_path, _ = QFileDialog.getOpenFileName(
            self,
            self.texts["browse_file"],
            initial_dir,
            "Executable Files (*.exe);;All Files (*.*)",
        )
        if not selected_path:
            return
        self.settings_page.input_ffmpeg_path.setText(os.path.normpath(selected_path))

    def _browse_model_dir(self):
        current_path = self.settings_page.input_model_dir.text().strip()
        initial_dir = current_path if current_path and os.path.isdir(current_path) else ""
        selected_path = QFileDialog.getExistingDirectory(
            self,
            self.texts["browse_folder"],
            initial_dir,
        )
        if not selected_path:
            return
        self.settings_page.input_model_dir.setText(os.path.normpath(selected_path))

    def _migrate_legacy_index(self):
        t = self.texts
        if not self._ensure_startup_migration_idle("feature_settings"):
            return
        from src.storage.migration_runner import needs_background_startup_migration

        if not needs_background_startup_migration():
            self.start_manual_legacy_migration()
            return
        confirm = t.get(
            "legacy_migration_confirm",
            "Import leftover npy/faiss vectors into Lance for the active profile? "
            "This does not re-encode videos. Continue?",
        )
        if not self.show_confirm_dialog(t.get("confirm_title", "Confirm"), confirm):
            return
        self.start_manual_legacy_migration()

    def _run_pc_migrate_worker(self, kind: str, path: str, *, target_data_root: str = ""):
        kind_key = str(kind or "").strip().lower()
        if kind_key == "export":
            title = self.texts.get("pc_migrate_export_progress_title", "导出迁移包")
            label = self.texts.get("pc_migrate_export_progress_label", "正在导出应用数据…")
        else:
            title = self.texts.get("pc_migrate_import_progress_title", "导入迁移包")
            label = self.texts.get("pc_migrate_import_progress_label", "正在导入应用数据…")

        dialog = AppBusyDialog(
            self,
            title=title,
            label=label,
            maximum=100,
            minimum_width=460,
        )
        dialog.setValue(0)
        dialog.show()
        QApplication.processEvents()

        worker = PcMigrateWorker(kind_key, path, target_data_root=target_data_root)
        loop = QEventLoop()
        box = {"result": None, "error": None}

        def _on_progress(value, text):
            dialog.setValue(max(0, min(100, int(value))))
            message = str(text or "").strip()
            if message:
                dialog.setLabelText(message)

        def _on_finished(payload):
            box["result"] = dict(payload or {})
            dialog.setValue(100)
            loop.quit()

        def _on_error(message):
            box["error"] = str(message or "").strip() or "pc migrate failed"
            loop.quit()

        worker.progress_signal.connect(_on_progress)
        worker.finished_signal.connect(_on_finished)
        worker.error_signal.connect(_on_error)
        worker.start()
        loop.exec()
        shutdown_thread(worker)
        dialog.close()
        if box["error"]:
            raise RuntimeError(box["error"])
        return box["result"] or {}

    def _export_pc_migrate_bundle(self):
        from src.services.pc_migrate_service import suggest_export_dir_name

        t = self.texts
        parent = QFileDialog.getExistingDirectory(
            self,
            t.get("pc_migrate_export_pick_parent", "选择导出位置（将在其中新建文件夹）"),
            "",
        )
        if not parent:
            return
        dest = os.path.normpath(os.path.join(parent, suggest_export_dir_name()))
        if os.path.exists(dest) and os.listdir(dest):
            self.show_info_dialog(
                t.get("warning_title", "注意"),
                t.get("pc_migrate_export_dest_busy", "目标文件夹已存在且非空：{path}").format(path=dest),
                kind="warning",
            )
            return
        if not self.show_confirm_dialog(
            t.get("confirm_title", "确认"),
            t.get(
                "pc_migrate_export_confirm",
                "导出应用数据到：\n{path}\n\n不含模型与 API 密钥。请将整个文件夹拷到新电脑后再导入。",
            ).format(path=dest),
        ):
            return
        try:
            os.makedirs(dest, exist_ok=True)
            result = self._run_pc_migrate_worker("export", dest)
        except Exception as exc:
            self.show_error_dialog(t.get("pc_migrate_export_failed", "导出迁移包失败"), exc)
            return
        msg = t.get(
            "pc_migrate_export_done",
            "已导出迁移包：\n{path}\n\n文件数：{files}，视频库：{libraries}",
        ).format(
            path=result.get("dest_dir") or dest,
            files=result.get("file_count", 0),
            libraries=result.get("library_count", 0),
        )
        self.settings_page.lbl_status.setText(msg)
        self.show_info_dialog(t.get("success_title", "完成"), msg, kind="success")

    def _prompt_library_remaps(self, missing_paths: list[str]) -> dict[str, str]:
        if not missing_paths:
            return {}
        from ui.dialogs.pc_migrate_remap import PcMigrateRemapDialog

        dialog = PcMigrateRemapDialog(
            self,
            texts=self.texts,
            missing_paths=list(missing_paths),
            is_dark=bool(getattr(self, "is_dark", True)),
        )
        if dialog.exec() != dialog.Accepted:
            return {}
        return dialog.remaps()

    def _import_pc_migrate_bundle(self):
        from src.services.pc_migrate_service import apply_library_path_remaps, load_pc_migrate_manifest

        t = self.texts
        bundle = QFileDialog.getExistingDirectory(
            self,
            t.get("pc_migrate_import_pick_bundle", "选择迁移包文件夹（含 manifest.json）"),
            "",
        )
        if not bundle:
            return
        try:
            manifest = load_pc_migrate_manifest(bundle)
        except Exception as exc:
            self.show_error_dialog(t.get("pc_migrate_import_invalid", "不是有效的迁移包"), exc)
            return

        current_root = get_configured_data_root(load_config())
        target = QFileDialog.getExistingDirectory(
            self,
            t.get(
                "pc_migrate_import_pick_target",
                "选择本机数据根目录（将写入 data/；须为空或新建）",
            ),
            current_root or "",
        )
        if not target:
            return
        target = os.path.normpath(os.path.abspath(os.path.expanduser(target)))
        exported_at = str((manifest or {}).get("exported_at") or "")
        if not self.show_confirm_dialog(
            t.get("confirm_title", "确认"),
            t.get(
                "pc_migrate_import_confirm",
                "从迁移包导入到：\n{path}\n\n导出时间：{exported_at}\n文件约：{files}\n\n"
                "目标 data/ 必须为空。导入后需重启应用；模型请在新电脑另行准备。",
            ).format(
                path=target,
                exported_at=exported_at or "-",
                files=(manifest or {}).get("file_count", "?"),
            ),
        ):
            return
        try:
            result = self._run_pc_migrate_worker("import", bundle, target_data_root=target)
        except Exception as exc:
            self.show_error_dialog(t.get("pc_migrate_import_failed", "导入迁移包失败"), exc)
            return

        missing = list(result.get("missing_libraries") or [])
        remapped = 0
        if missing:
            remaps = self._prompt_library_remaps(missing)
            if remaps:
                try:
                    remap_result = apply_library_path_remaps(remaps)
                    remapped = int(remap_result.get("remapped") or 0)
                except Exception as exc:
                    self.show_error_dialog(
                        t.get("pc_migrate_remap_failed", "库路径重绑失败"),
                        exc,
                    )

        self.load_settings_values()
        if hasattr(self, "refresh_library_table"):
            try:
                self.refresh_library_table()
            except Exception:
                pass
        if hasattr(self, "refresh_dialogue_library_table"):
            try:
                self.refresh_dialogue_library_table()
            except Exception:
                pass
        msg = t.get(
            "pc_migrate_import_done",
            "导入完成。数据目录：{path}\n文件数：{files}\n缺失库路径：{missing}\n已重绑：{remapped}\n\n请重启 VideoSeek 后再搜索。",
        ).format(
            path=result.get("target_data_root") or target,
            files=result.get("file_count", 0),
            missing=len(missing),
            remapped=remapped,
        )
        self.settings_page.lbl_status.setText(msg)
        self.show_info_dialog(t.get("success_title", "完成"), msg, kind="success")

    def _migrate_model_root(self):
        t = self.texts
        try:
            config = load_config()
            source = get_effective_model_dir(config=config)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_settings.py:1699')
            self.show_error_dialog(t["model_root_move_failed"], exc)
            return
        if not source or not os.path.isdir(source):
            self.show_info_dialog(t["warning_title"], t["model_root_move_source_missing"], kind="warning")
            return
        initial = source
        dest = QFileDialog.getExistingDirectory(self, t["model_root_move_pick_target"], initial)
        if not dest:
            return
        dest = os.path.normpath(os.path.abspath(os.path.expanduser(dest)))
        if os.path.normcase(dest) == os.path.normcase(source):
            self.show_info_dialog(t["warning_title"], t["model_root_move_same_path"], kind="warning")
            return
        if not self.show_confirm_dialog(t["confirm_title"], t["model_root_move_confirm"].format(source=source, dest=dest)):
            self.settings_page.lbl_status.setText(t["settings_hint"])
            return
        try:
            result = self._run_storage_root_migration("model", dest)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_settings.py:1718')
            self.show_error_dialog(t["model_root_move_failed"], exc)
            return
        if not result.get("migrated") and result.get("reason") == "same_path":
            return
        self.load_settings_values()
        synced = sync_model_dir_to_config()
        if synced:
            self.settings_page.input_model_dir.setText(synced)
        self.check_runtime_resources(show_dialog=False)
        self.push_inference_status()
        old_path = str(result.get("old_model_dir", "") or "")
        new_path = str(result.get("new_model_dir", "") or "")
        detail = str(t.get("model_root_move_success_detail") or "").strip()
        if detail and old_path and new_path:
            msg = detail.format(old_path=old_path, new_path=new_path)
        else:
            msg = t["model_root_move_success"].format(path=new_path or dest)
        self.settings_page.lbl_status.setText(msg)
        self.show_info_dialog(t["success_title"], msg, kind="success")
        self.offer_cleanup_old_after_storage_migrate("model", result)
        self.refresh_pending_cleanup_actions()
