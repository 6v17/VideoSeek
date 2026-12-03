"""Sampling rate preview and the rules dialog on the settings page."""

from src.app.config import DEFAULT_CONFIG
from src.utils import (
    ensure_sampling_fps_rules_open_tail,
    normalize_sampling_fps_mode,
    normalize_sampling_fps_rules_text,
    resolve_sampling_fps,
    uniform_sampling_fps,
    validate_sampling_fps_rules_full_coverage,
)
from ui.dialogs import SamplingRulesDialog


class SettingsSamplingMixin:
    """Shows how the chosen sampling rate lands on a video, and edits the rules.

    Mixed into ``ui.windows.settings.SettingsGuiMixin``.
    """

    def _bind_sampling_preview_signals(self):
        if getattr(self, "_sampling_preview_bound", False):
            return
        self._sampling_preview_bound = True
        self.settings_page.input_fps.valueChanged.connect(self.update_sampling_preview)
        self.settings_page.input_sampling_fps_mode.currentIndexChanged.connect(self._handle_sampling_mode_preview_changed)
        self.settings_page.input_sampling_fps_mode.currentIndexChanged.connect(self._handle_sampling_mode_feedback_changed)
        self.settings_page.input_sampling_fps_rules.textChanged.connect(self.update_sampling_preview)
        self.settings_page.input_sampling_fps_rules.textChanged.connect(self.update_sampling_rules_feedback)

    def _handle_sampling_mode_preview_changed(self, *_args):
        self._ensure_dynamic_sampling_defaults()
        self.update_sampling_preview()

    def _handle_sampling_mode_feedback_changed(self, *_args):
        self._ensure_dynamic_sampling_defaults()
        self.update_sampling_rules_feedback()

    def _open_sampling_rules_dialog(self):
        page = self.settings_page
        if normalize_sampling_fps_mode(page.get_sampling_fps_mode()) == "dynamic":
            rules_text = page.get_sampling_fps_rules_text()
        else:
            rules_text = f"0-={page.input_fps.value():g}"
        if not str(rules_text or "").strip():
            rules_text = f"0-={page.input_fps.value():g}"
        dialog = SamplingRulesDialog(
            parent=self,
            is_dark=self.is_dark_mode,
            language=self.language,
            rules_text=rules_text,
        )
        if not dialog.exec():
            return
        applied = dialog.rules_text()
        uniform = uniform_sampling_fps(applied)
        if uniform is not None:
            page.set_sampling_fps_mode("fixed")
            page.input_fps.setValue(uniform)
            page.set_sampling_fps_rules_text(f"0-={uniform:g}")
        else:
            page.set_sampling_fps_mode("dynamic")
            page.set_sampling_fps_rules_text(applied)
        self.update_sampling_rules_feedback()
        self.update_sampling_preview()

    def _ensure_dynamic_sampling_defaults(self):
        if normalize_sampling_fps_mode(self.settings_page.get_sampling_fps_mode()) != "dynamic":
            return
        current_rules_text = normalize_sampling_fps_rules_text(self.settings_page.get_sampling_fps_rules_text())
        if current_rules_text:
            return
        self.settings_page.set_sampling_fps_rules_text(DEFAULT_CONFIG["sampling_fps_rules"])

    def update_sampling_rules_feedback(self):
        current_rules_text = self.settings_page.get_sampling_fps_rules_text()
        rules_text = normalize_sampling_fps_rules_text(current_rules_text)
        sampling_fps_mode = normalize_sampling_fps_mode(self.settings_page.get_sampling_fps_mode())
        if sampling_fps_mode == "dynamic":
            rules_text = ensure_sampling_fps_rules_open_tail(rules_text, default_tail_fps=1)
        if current_rules_text != rules_text:
            self.settings_page.set_sampling_fps_rules_text(rules_text)
            return
        if sampling_fps_mode != "dynamic":
            self.settings_page.set_sampling_rules_error_state(False)
            return

        is_valid, _ = validate_sampling_fps_rules_full_coverage(rules_text)
        if rules_text and not is_valid:
            self.settings_page.set_sampling_rules_error_state(True)
            return

        self.settings_page.set_sampling_rules_error_state(False)

    def update_sampling_preview(self):
        base_fps = float(self.settings_page.input_fps.value())
        sampling_fps_mode = normalize_sampling_fps_mode(self.settings_page.get_sampling_fps_mode())
        rules_text = normalize_sampling_fps_rules_text(self.settings_page.get_sampling_fps_rules_text())
        if sampling_fps_mode == "dynamic":
            rules_text = ensure_sampling_fps_rules_open_tail(rules_text, default_tail_fps=1)
        rules_valid, _ = validate_sampling_fps_rules_full_coverage(rules_text)
        if sampling_fps_mode == "dynamic" and rules_text and not rules_valid:
            return
        samples = [
            ("2m", 120.0),
            ("10m", 600.0),
            ("30m", 1800.0),
            ("2h", 7200.0),
        ]
        preview_parts = []
        for label, duration_sec in samples:
            fps_value = resolve_sampling_fps(
                duration_sec=duration_sec,
                config={
                    "fps": base_fps,
                    "sampling_fps_mode": sampling_fps_mode,
                    "sampling_fps_rules": rules_text,
                },
            )
            frame_count = max(1, int(round(duration_sec * fps_value)))
            if self.language == "zh":
                preview_parts.append(f"{label} -> {fps_value:.2f} FPS / ~{frame_count}\u5e27")
            else:
                preview_parts.append(f"{label} -> {fps_value:.2f} FPS / ~{frame_count} frames")

        if self.language != "zh":
            prefix = "Fixed sampling" if sampling_fps_mode == "fixed" else "Duration-range sampling"
        else:
            prefix = "\u56fa\u5b9a\u91c7\u6837" if sampling_fps_mode == "fixed" else "\u603b\u957f\u5ea6\u533a\u95f4\u91c7\u6837"
        self.settings_page.hint_sampling_fps_preview.setText(f"{prefix}: " + " | ".join(preview_parts))
