"""One-time notice when a clip or still is written outside a video library."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox

from src.services.clip_export_service import (
    acknowledge_outside_library_export,
    destination_needs_outside_library_prompt,
)
from ui.dialogs.shell import VSDialogShell
from ui.widgets.button_roles import set_button_role


def confirm_outside_library_export(parent, dest_path: str, texts: dict | None = None) -> bool:
    """Return False only when the user cancels the one-time notice.

    Remembering the folder is optional. Export stays allowed either way.
    """
    texts = texts or {}
    if not destination_needs_outside_library_prompt(dest_path):
        return True

    dialog = VSDialogShell(
        parent,
        title=texts.get("export_outside_title", "导出到库外"),
        body=texts.get(
            "export_outside_body",
            "这个目录不在视频库里。导出仍会继续。勾选后，再写到这个目录不再询问。",
        ),
        kind="info",
    )
    remember = QCheckBox(texts.get("export_outside_remember", "记住这个目录"))
    remember.setChecked(True)
    dialog.content_layout.addWidget(remember, 0, Qt.AlignmentFlag.AlignLeft)
    choice = {"ok": False}

    def _accept() -> None:
        choice["ok"] = True
        dialog.accept()

    cancel = dialog.add_footer_button(
        texts.get("export_outside_cancel", "取消"),
        on_click=dialog.reject,
    )
    set_button_role(cancel, "GhostButton")
    confirm = dialog.add_footer_button(
        texts.get("export_outside_continue", "继续导出"),
        on_click=_accept,
        default=True,
    )
    set_button_role(confirm, "PrimaryButton")
    dialog.exec()
    if not choice["ok"]:
        return False
    acknowledge_outside_library_export(dest_path, remember=remember.isChecked())
    return True
