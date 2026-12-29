from __future__ import annotations

import copy
import json
import os
from typing import Any, Mapping

from src.app.config import load_config, save_config
from src.app.logging_utils import get_logger
from src.core.understanding.types import (
    UnderstandingInputKind,
    UnderstandingModality,
    UnderstandingOutputKind,
    UnderstandingTask,
    normalize_enum_value,
)
from src.services.understanding_paths import (
    build_component_id,
    build_component_install_relpath,
    get_builtin_component_manifest_path,
    get_builtin_components_dir,
    get_builtin_profiles_dir,
    get_component_dir,
    get_component_manifest_path,
    get_profile_dir,
    get_profile_manifest_path,
    get_understanding_components_root,
    get_understanding_profiles_root,
    get_understanding_root,
)
from src.utils import get_configured_model_dir

logger = get_logger("understanding_resource_service")

UNDERSTANDING_COMPONENT_KIND = "understanding_component"
UNDERSTANDING_PROFILE_KIND = "understanding_profile"
UNDERSTANDING_MANIFEST_VERSION = 1
UNDERSTANDING_MANIFEST_FILENAME = "understanding_manifest.json"
PROFILE_MANIFEST_FILENAME = "profile_manifest.json"
SEARCH_MODEL_MANIFEST_FILENAME = "model_manifest.json"

DEFAULT_UNDERSTANDING_PROFILES = [
    {
        "id": "vision_baseline_v1",
        "display_name": "视觉基础版",
        "profile_dir": "vision_baseline_v1",
        "enabled": True,
    }
]

_CUSTOM_PROMPT_MAX_CHARS = 4000

DEFAULT_REMOTE_VLM_CONFIG = {
    "provider_mode": "local",
    "provider_preset": "lm_studio",
    "base_url": "http://127.0.0.1:1234/v1",
    "model": "qwen3-vl-8b-instruct",
    "api_keys": {},
    "caption_language": "zh",
    "understanding_mode": "motion",
    "use_custom_prompts": False,
    "custom_caption_prompt": "",
    "custom_tag_prompt": "",
    "custom_motion_prompt": "",
    "prompt": (
        "为这一视频帧提取简洁中文标签。只输出 JSON："
        '{"tags":["标签1","标签2"]}。'
        "标签覆盖人物/角色、场景地点、可见物体、动作、氛围风格；"
        "每条2-8字，不要句子，不要解释，不要 markdown。"
    ),
    "timeout_sec": 120,
    "max_tokens": 192,
    "concurrency": 2,
}

REMOTE_VLM_MODE_LOCAL = "local"
REMOTE_VLM_MODE_CLOUD = "cloud"
REMOTE_VLM_PRESET_CUSTOM = "custom"

REMOTE_VLM_PRESETS: dict[str, dict[str, str]] = {
    "lm_studio": {
        "mode": REMOTE_VLM_MODE_LOCAL,
        "base_url": "http://127.0.0.1:1234/v1",
        "model": "qwen3-vl-8b-instruct",
    },
    "ollama": {
        "mode": REMOTE_VLM_MODE_LOCAL,
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen3-vl-8b-instruct",
    },
    "openai": {
        "mode": REMOTE_VLM_MODE_CLOUD,
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o",
    },
    "dashscope": {
        "mode": REMOTE_VLM_MODE_CLOUD,
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen3-vl-plus",
    },
    "siliconflow": {
        "mode": REMOTE_VLM_MODE_CLOUD,
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "Qwen/Qwen2.5-VL-32B-Instruct",
    },
}

# DashScope retires vision ids without keeping them on /v1/models. Map only the
# official names we used to preset, and only when the endpoint is DashScope.
DASHSCOPE_RETIRED_VLM_MODELS = {
    "qwen-vl-max": "qwen3-vl-plus",
    "qwen-vl-max-latest": "qwen3-vl-plus",
    "qwen-vl-plus": "qwen3-vl-plus",
    "qwen-vl-plus-latest": "qwen3-vl-plus",
}

LOCAL_VLM_PRESET_IDS = ("lm_studio", "ollama", REMOTE_VLM_PRESET_CUSTOM)
CLOUD_VLM_PRESET_IDS = ("openai", "dashscope", "siliconflow", REMOTE_VLM_PRESET_CUSTOM)
REMOTE_VLM_API_KEY_PRESET_IDS = frozenset(CLOUD_VLM_PRESET_IDS)

CAPTION_LANGUAGE_ZH = "zh"
CAPTION_LANGUAGE_EN = "en"
SUPPORTED_CAPTION_LANGUAGES = {CAPTION_LANGUAGE_ZH, CAPTION_LANGUAGE_EN}

UNDERSTANDING_MODE_TAGS = "tags"
UNDERSTANDING_MODE_SUMMARY = "summary"  # legacy on-disk store only
UNDERSTANDING_MODE_MOTION = "motion"
SUPPORTED_UNDERSTANDING_MODES = {
    UNDERSTANDING_MODE_TAGS,
    UNDERSTANDING_MODE_MOTION,
}
# Includes summary so path iteration still finds old summaries/ bundles.
SPLIT_UNDERSTANDING_MODES = (
    UNDERSTANDING_MODE_TAGS,
    UNDERSTANDING_MODE_SUMMARY,
    UNDERSTANDING_MODE_MOTION,
)
# Recap / VO / FCPXML uses a separate LLM job (see recap_service), not these vision modes.

# Tag mode: searchable footage tags.
# Lean on DeepSeek-style *dimensions as a short checklist* (what editors search),
# not a fill-every-slot ontology (no shot size / faction / symbolism / mood essays).
TAG_LANGUAGE_PROMPTS = {
    CAPTION_LANGUAGE_ZH: (
        "任务：给「文搜找片」打短标签。只输出 JSON："
        '{"tags":["标签1","标签2","标签3"]}。\n'
        "按下面清单扫一眼画面，有则写、无则跳过（不要为填格子编词）：\n"
        "1) 人物外貌/服饰（发型发色、五官、胡须眼镜、衣服颜色款式、年龄体型感）\n"
        "2) 具体动作/事件（跑、抱、哭、爆炸…；禁止空泛的起身/互动/出现）\n"
        "3) 场景/环境（厨房、街道夜景、办公室…；禁止只写室内/室外）\n"
        "4) 主体道具（仅画面明确主体；人手顺带拿的手机/杯子不要）\n"
        "5) 可见情绪（哭、笑、怒…；不要写氛围/象征）\n"
        "6) 天气/光线（若明显：雨、雪、逆光、霓虹…）\n"
        "有人时禁止只写男人/女人：外貌或服饰至少 2 个；怼脸/特写同理。\n"
        "禁止：景别（近景/特写/跟拍）、阵营、象征、构图黑话、句子、markdown。\n"
        "宁少勿凑；画面丰富时可到约 16 条，每条 2–8 字。"
    ),
    CAPTION_LANGUAGE_EN: (
        "Task: short tags for text-search footage retrieval. "
        'Output JSON only: {"tags":["tag1","tag2","tag3"]}.\n'
        "Scan this short checklist—write only what is clearly visible; skip empty slots "
        "(do not invent filler):\n"
        "1) Person look/clothes (hair, face, beard/glasses, clothing color/style, age/build)\n"
        "2) Concrete action/event (run, hug, cry, explode…; ban vague stand-up/interact/appear)\n"
        "3) Place/setting (kitchen, night street, office…; ban indoor/outdoor alone)\n"
        "4) Subject prop (only if clearly the subject; ignore phone/cup held casually)\n"
        "5) Visible emotion (cry, smile, anger…; no mood/symbolism)\n"
        "6) Weather/light if obvious (rain, snow, backlight, neon…)\n"
        "If a person is visible: never bare man/woman—at least 2 look/clothes tags; "
        "same for face close-ups.\n"
        "Forbidden: shot size (close-up/medium/follow), faction, symbolism, composition jargon, "
        "sentences, markdown.\n"
        "Fewer beats filler; up to about 16 short tags (1–3 words) when rich."
    ),
}
# Keep old name as alias so existing imports/tests keep working.
CAPTION_LANGUAGE_PROMPTS = TAG_LANGUAGE_PROMPTS

# Motion mode: editor-facing shot notes (what is on screen and how it changes).
# 「主体」= what the eye lands on first (compositional focus), NOT pixel area, NOT story protagonist.
MOTION_LANGUAGE_PROMPTS = {
    CAPTION_LANGUAGE_ZH: (
        "你在为时间轴剪辑整理单个镜头素材。输入是同一镜头段按时间顺序抽取的抽帧图（1–4 帧：单帧、两帧、三帧或四宫格）；"
        "附带帧序/时间说明时以说明为准；按时间顺序观察，不要当成同时分屏，也不要输出排序过程。\n\n"
        "只输出 JSON 对象本身，不要 Markdown、代码块或 ```json 围栏，不要解释、过程分析、镜头编号、名词堆砌或剧情脑补。"
        "字段固定且仅两个：\n"
        '{"visible":"...","change":"..."}\n'
        "两个值各一句，约 20–40 字；必须单行，内部不要用英文双引号（必要时用中文引号），不要尾随逗号。\n\n"
        "visible：写镜头段里一眼先看到、贯穿画面的主体，以及场景和正在做什么。主体优先级：人物脸/特写 > 前景关键物 > 醒目景物 > 背景大面积物，"
        "不要选背景面积最大者；写清是什么、在哪、动作/表情/关键道具，不要只写「有人」「室内」。无明确人物时写最醒目的前景物或景物及状态。"
        "多帧主体不一致时以贯穿镜头的主体为准；无贯穿主体时写最早帧主体；单帧写当前画面。景别/拍摄角度清楚时带上（特写/近景/中景/全景、平视/俯拍等）；"
        "只写主体当前状态，不要把从早到晚的变化重复写进 visible，镜头运动也放 change。\n\n"
        "change：写从最早到最晚可确认的有意义变化，帮助剪辑判断动作起止和切点：动作起止或是否仍在进行、表情转折、姿态/位置变化（方向可确认才写）、"
        "主体入画/出画、镜头运动或景别变化（固定/推近/拉远/摇/跟/手持，中景切特写等）、光线变化。"
        "正反打/对话切镜写清「由 A 机位/人物切到 B 机位/人物」，不要编造画面没有的转身走位。没有变化、单帧或只有无意义微动写「无明显变化」。"
        "动作到末帧仍未完成时写「仍在进行」；多帧只覆盖局部时按实际可见写，不补全中间过程或镜头段。背景路人、无关杂物不要写进 change。"
        "画面里可见张口/口型变化才写，不要写台词、画外音或说话人身份。\n\n"
        "边界：只写看得见的内容；不猜身份关系、前因后果、后续剧情、台词、画外音或情绪动机；不用「可能/似乎/像是」等推测词。"
        "不要直接写「适合放哪/转场/切点建议/剪辑建议」，用上面的事实支持剪辑判断。"
    ),
    CAPTION_LANGUAGE_EN: (
        "You are preparing one shot for timeline editing. Input is 1–4 frames sampled from one shot in time order "
        "(single frame, pair, triple, or 2x2 grid); follow any explicit frame-order/time note; read them in time order, "
        "not as a simultaneous split screen, and do not describe the ordering process.\n\n"
        "Output only the JSON object itself — no Markdown, code fences, or ```json blocks; no explanation, process notes, "
        "shot number, keyword dump, or plot guessing. Exactly two fields:\n"
        '{"visible":"...","change":"..."}\n'
        "Each value is one single-line sentence, about 15–35 words; no unescaped double quotes inside the values; no trailing commas.\n\n"
        "visible: the subject your eye lands on and follows through the shot, plus setting and visible action. "
        "Subject priority: face/close-up > foreground key object > striking place/scenery > large background area "
        "(never choose the largest background area just because it is big); say what it is, where, and what it is doing, "
        "including clear expressions and key props; never just 'someone' or 'indoor'. With no clear person, describe the "
        "most striking foreground object or place and its state. If the subject changes across frames, use the subject that "
        "runs through the shot; if none, use the earliest frame; for a single frame, describe the current picture. Include shot "
        "scale/camera angle when clear (close-up/medium/wide, eye-level/high angle, etc.); describe the subject's current state "
        "only, do not repeat changes from earliest to latest in visible, and put camera movement in change.\n\n"
        "change: confirmed meaningful change from earliest to latest, giving an editor what they need for action start/stop and cut points: "
        "action starts/ends or is still in progress, expression turn, pose/position change (only when direction is clear), "
        "subject entering/leaving frame, camera movement or framing change (static/push/pull/pan/follow/handheld, medium to close-up, etc.), "
        "light change. For shot-reverse-shot dialogue, state the switch from camera/person A to camera/person B instead of inventing body turns. "
        'If nothing changes, a single frame, or only trivial motion, write "no obvious change". If the action is still unfinished in the last frame, '
        'write "still in progress"; if frames cover only part of the shot, describe only what is visible and do not fill in intermediate steps or '
        "the rest of the shot. Keep background extras and clutter out of change. Write visible mouth movement only when seen; do not include dialogue, "
        "off-screen speech, or speaker identity.\n\n"
        "Boundaries: only what is visible; do not guess identities/relationships, causes/results, later plot, dialogue, off-screen voice, or motives; "
        "avoid speculative words like 'maybe/seems'. Do not write direct editing advice (where it fits, transition, cut suggestions); supply the "
        "facts above so the editor can decide."
    ),
}

def normalize_caption_language(value, *, default: str = CAPTION_LANGUAGE_ZH) -> str:
    text = str(value or "").strip().lower()
    if text in SUPPORTED_CAPTION_LANGUAGES:
        return text
    fallback = str(default or CAPTION_LANGUAGE_ZH).strip().lower()
    return fallback if fallback in SUPPORTED_CAPTION_LANGUAGES else CAPTION_LANGUAGE_ZH


def normalize_understanding_mode(value, *, default: str = UNDERSTANDING_MODE_TAGS) -> str:
    text = str(value or "").strip().lower()
    if text in SUPPORTED_UNDERSTANDING_MODES:
        return text
    # Legacy path / on-disk summaries/ store — accept for loading old bundles.
    if text == UNDERSTANDING_MODE_SUMMARY or text in {
        "caption",
        "captions",
        "describe",
        "description",
        "descriptions",
    }:
        return UNDERSTANDING_MODE_SUMMARY
    # Accept a few aliases from older UI copy.
    if text in {"tag", "label", "labels"}:
        return UNDERSTANDING_MODE_TAGS
    if text in {"motion", "movement", "change", "changes"}:
        return UNDERSTANDING_MODE_MOTION
    fallback = str(default or UNDERSTANDING_MODE_TAGS).strip().lower()
    if fallback == UNDERSTANDING_MODE_SUMMARY:
        return UNDERSTANDING_MODE_SUMMARY
    return fallback if fallback in SUPPORTED_UNDERSTANDING_MODES else UNDERSTANDING_MODE_TAGS


def get_tag_prompt_for_language(language: str) -> str:
    return TAG_LANGUAGE_PROMPTS[normalize_caption_language(language)]


def get_caption_prompt_for_language(language: str) -> str:
    # Historical name: chunk prompt for tags mode. Prefer get_tag_prompt_for_language.
    return get_tag_prompt_for_language(language)


def get_motion_prompt_for_language(language: str) -> str:
    return MOTION_LANGUAGE_PROMPTS[normalize_caption_language(language)]


def normalize_use_custom_prompts(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value or "").strip().lower()
    return text in {"1", "true", "yes", "on"}


def normalize_custom_prompt_text(value) -> str:
    text = str(value or "").strip()
    if len(text) > _CUSTOM_PROMPT_MAX_CHARS:
        return text[:_CUSTOM_PROMPT_MAX_CHARS]
    return text


def resolve_tag_prompt(settings: Mapping[str, Any] | None) -> str:
    raw = dict(settings or {})
    language = normalize_caption_language(raw.get("caption_language", CAPTION_LANGUAGE_ZH))
    custom = normalize_custom_prompt_text(raw.get("custom_tag_prompt") or raw.get("custom_caption_prompt"))
    if normalize_use_custom_prompts(raw.get("use_custom_prompts")) and custom:
        return custom
    return get_tag_prompt_for_language(language)


def resolve_motion_prompt(settings: Mapping[str, Any] | None) -> str:
    raw = dict(settings or {})
    language = normalize_caption_language(raw.get("caption_language", CAPTION_LANGUAGE_ZH))
    custom = normalize_custom_prompt_text(raw.get("custom_motion_prompt"))
    if normalize_use_custom_prompts(raw.get("use_custom_prompts")) and custom:
        return custom
    return get_motion_prompt_for_language(language)


def resolve_caption_prompt(settings: Mapping[str, Any] | None) -> str:
    """Chunk VLM prompt for the active understanding mode."""
    raw = dict(settings or {})
    mode = normalize_understanding_mode(raw.get("understanding_mode", UNDERSTANDING_MODE_TAGS))
    if mode == UNDERSTANDING_MODE_MOTION:
        return resolve_motion_prompt(raw)
    # tags, and legacy summary → tag prompt (summary generation UI removed)
    return resolve_tag_prompt(raw)


def _normalize_vlm_base_url_for_compare(base_url: str) -> str:
    text = str(base_url or "").strip().rstrip("/").lower()
    if not text:
        return ""
    if text.endswith("/v1"):
        return text
    return f"{text}/v1"


def normalize_remote_vlm_provider_mode(value, *, default: str = REMOTE_VLM_MODE_LOCAL) -> str:
    text = str(value or "").strip().lower()
    if text in {REMOTE_VLM_MODE_LOCAL, REMOTE_VLM_MODE_CLOUD}:
        return text
    fallback = str(default or REMOTE_VLM_MODE_LOCAL).strip().lower()
    return fallback if fallback in {REMOTE_VLM_MODE_LOCAL, REMOTE_VLM_MODE_CLOUD} else REMOTE_VLM_MODE_LOCAL


def normalize_remote_vlm_provider_preset(value, *, mode: str | None = None) -> str:
    text = str(value or "").strip().lower()
    if text == REMOTE_VLM_PRESET_CUSTOM:
        return REMOTE_VLM_PRESET_CUSTOM
    if text in REMOTE_VLM_PRESETS:
        preset_mode = REMOTE_VLM_PRESETS[text]["mode"]
        if mode and preset_mode != mode:
            return REMOTE_VLM_PRESET_CUSTOM
        return text
    return REMOTE_VLM_PRESET_CUSTOM


def resolve_remote_vlm_provider_settings(raw_remote_vlm: Mapping[str, Any]) -> tuple[str, str]:
    raw = dict(raw_remote_vlm or {})
    base_url = str(raw.get("base_url", "") or "").strip()
    has_cloud_api_key = bool(normalize_remote_vlm_api_keys(raw.get("api_keys")))
    explicit_mode = str(raw.get("provider_mode", "") or "").strip().lower()
    explicit_preset = str(raw.get("provider_preset", "") or "").strip().lower()
    has_explicit_mode = "provider_mode" in raw and bool(explicit_mode)
    has_explicit_preset = "provider_preset" in raw and bool(explicit_preset)

    if has_explicit_preset and explicit_preset in REMOTE_VLM_PRESETS:
        preset_mode = REMOTE_VLM_PRESETS[explicit_preset]["mode"]
        mode = normalize_remote_vlm_provider_mode(explicit_mode, default=preset_mode) if has_explicit_mode else preset_mode
        return mode, explicit_preset

    if has_explicit_mode and has_explicit_preset and explicit_preset == REMOTE_VLM_PRESET_CUSTOM:
        return normalize_remote_vlm_provider_mode(explicit_mode), REMOTE_VLM_PRESET_CUSTOM

    normalized_url = _normalize_vlm_base_url_for_compare(base_url)
    for preset_id, preset in REMOTE_VLM_PRESETS.items():
        if normalized_url and normalized_url == _normalize_vlm_base_url_for_compare(preset["base_url"]):
            return preset["mode"], preset_id

    if has_cloud_api_key or (
        normalized_url.startswith("https://")
        and "127.0.0.1" not in normalized_url
        and "localhost" not in normalized_url
    ):
        return REMOTE_VLM_MODE_CLOUD, REMOTE_VLM_PRESET_CUSTOM

    if normalized_url:
        return REMOTE_VLM_MODE_LOCAL, REMOTE_VLM_PRESET_CUSTOM

    if has_explicit_mode or has_explicit_preset:
        mode = normalize_remote_vlm_provider_mode(explicit_mode)
        preset = normalize_remote_vlm_provider_preset(explicit_preset, mode=mode)
        return mode, preset

    return REMOTE_VLM_MODE_LOCAL, "lm_studio"


def get_remote_vlm_preset_defaults(preset_id: str) -> dict[str, str]:
    preset = REMOTE_VLM_PRESETS.get(str(preset_id or "").strip().lower())
    if not preset:
        return {}
    return {"base_url": preset["base_url"], "model": preset["model"]}


def list_remote_vlm_preset_ids(*, mode: str) -> tuple[str, ...]:
    normalized_mode = normalize_remote_vlm_provider_mode(mode)
    if normalized_mode == REMOTE_VLM_MODE_CLOUD:
        return CLOUD_VLM_PRESET_IDS
    return LOCAL_VLM_PRESET_IDS


def normalize_remote_vlm_api_keys(raw: Mapping[str, Any] | None) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, str] = {}
    for key, value in raw.items():
        preset = normalize_remote_vlm_provider_preset(str(key or ""))
        if preset not in REMOTE_VLM_API_KEY_PRESET_IDS:
            continue
        text = str(value or "").strip()
        if text:
            cleaned[preset] = text
    return cleaned


def remote_vlm_preset_supports_api_key(preset_id: str, *, mode: str | None = None) -> bool:
    preset = normalize_remote_vlm_provider_preset(preset_id, mode=mode)
    if preset not in REMOTE_VLM_API_KEY_PRESET_IDS:
        return False
    if preset == REMOTE_VLM_PRESET_CUSTOM:
        return normalize_remote_vlm_provider_mode(mode) == REMOTE_VLM_MODE_CLOUD
    return REMOTE_VLM_PRESETS.get(preset, {}).get("mode") == REMOTE_VLM_MODE_CLOUD


def get_remote_vlm_api_key_for_preset(
    raw_remote_vlm: Mapping[str, Any],
    preset_id: str,
    *,
    mode: str | None = None,
) -> str:
    preset = normalize_remote_vlm_provider_preset(preset_id, mode=mode)
    if not remote_vlm_preset_supports_api_key(preset, mode=mode):
        return ""
    api_keys = normalize_remote_vlm_api_keys(raw_remote_vlm.get("api_keys"))
    return api_keys.get(preset, "")


def set_remote_vlm_api_key_for_preset(
    api_keys: Mapping[str, Any] | None,
    preset_id: str,
    api_key: str,
    *,
    mode: str | None = None,
) -> dict[str, str]:
    merged = normalize_remote_vlm_api_keys(api_keys)
    preset = normalize_remote_vlm_provider_preset(preset_id, mode=mode)
    if not remote_vlm_preset_supports_api_key(preset, mode=mode):
        return merged
    text = str(api_key or "").strip()
    if text:
        merged[preset] = text
    else:
        merged.pop(preset, None)
    return merged


def get_active_remote_vlm_api_key(settings: Mapping[str, Any]) -> str:
    mode = normalize_remote_vlm_provider_mode(settings.get("provider_mode", REMOTE_VLM_MODE_LOCAL))
    preset = normalize_remote_vlm_provider_preset(
        settings.get("provider_preset"),
        mode=mode,
    )
    return get_remote_vlm_api_key_for_preset(settings, preset, mode=mode)


def resolve_remote_vlm_caption_language(raw_remote_vlm: Mapping[str, Any]) -> str:
    explicit = str(raw_remote_vlm.get("caption_language", "") or "").strip()
    if explicit:
        return normalize_caption_language(explicit)
    prompt = str(raw_remote_vlm.get("prompt", "") or "").strip()
    if prompt == CAPTION_LANGUAGE_PROMPTS[CAPTION_LANGUAGE_EN] or prompt.startswith("Describe this video frame") or (
        "Extract concise English tags" in prompt
        or prompt.startswith("Look at the frame")
        or prompt.startswith("You are tagging footage")
    ):
        return CAPTION_LANGUAGE_EN
    if prompt == CAPTION_LANGUAGE_PROMPTS[CAPTION_LANGUAGE_ZH] or any(
        token in prompt for token in ("中文", "视频帧", "标签", "搜素材", "按标签找")
    ):
        return CAPTION_LANGUAGE_ZH
    return (
        CAPTION_LANGUAGE_EN
        if prompt
        and (
            "Describe" in prompt
            or "Extract concise English tags" in prompt
            or "Look at the frame" in prompt
            or "You are tagging footage" in prompt
        )
        else CAPTION_LANGUAGE_ZH
    )

def migrate_dashscope_vlm_model(model: str) -> str:
    text = str(model or "").strip()
    return DASHSCOPE_RETIRED_VLM_MODELS.get(text, text)


def _uses_dashscope_endpoint(base_url: str, preset: str = "") -> bool:
    if str(preset or "").strip().lower() == "dashscope":
        return True
    return "dashscope.aliyuncs.com" in str(base_url or "").lower()


def _uses_siliconflow_endpoint(base_url: str, preset: str = "") -> bool:
    if str(preset or "").strip().lower() == "siliconflow":
        return True
    return "siliconflow.cn" in str(base_url or "").lower()


def _uses_light_vlm_models_catalog(base_url: str, preset: str = "") -> bool:
    return _uses_dashscope_endpoint(base_url, preset) or _uses_siliconflow_endpoint(base_url, preset)


def pick_available_vlm_model(configured: str, available: list[str] | None) -> str:
    """Pick a vision id from the server catalog. Never falls back to a text model."""
    configured_id = str(configured or "").strip()
    migrated = migrate_dashscope_vlm_model(configured_id)
    names = [str(item).strip() for item in (available or []) if str(item).strip()]
    if configured_id and configured_id in names:
        return configured_id
    if migrated and migrated in names:
        return migrated
    vision = [
        item
        for item in names
        if any(hint in item.lower() for hint in ("vl", "vision", "gpt-4o"))
    ]
    for preferred in (
        "qwen3-vl-plus",
        "qwen3-vl-flash",
        "gpt-4o",
        "Qwen/Qwen2.5-VL-32B-Instruct",
    ):
        if preferred in names:
            return preferred
    if vision:
        return vision[0]
    return migrated or configured_id


def finalize_remote_vlm_settings(raw_remote_vlm: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(raw_remote_vlm, dict):
        raw_remote_vlm = {}
    remote_vlm = dict(DEFAULT_REMOTE_VLM_CONFIG)
    base_url = str(raw_remote_vlm.get("base_url", "") or remote_vlm["base_url"]).strip()
    if base_url:
        remote_vlm["base_url"] = base_url
    model = str(raw_remote_vlm.get("model", "") or remote_vlm["model"]).strip()
    if model:
        remote_vlm["model"] = model
    language = resolve_remote_vlm_caption_language(raw_remote_vlm)
    remote_vlm["caption_language"] = language
    remote_vlm["understanding_mode"] = normalize_understanding_mode(
        raw_remote_vlm.get("understanding_mode", DEFAULT_REMOTE_VLM_CONFIG["understanding_mode"])
    )
    remote_vlm["use_custom_prompts"] = normalize_use_custom_prompts(
        raw_remote_vlm.get("use_custom_prompts", DEFAULT_REMOTE_VLM_CONFIG["use_custom_prompts"])
    )
    # custom_caption_prompt kept for backward compatibility (maps to tag prompt).
    # custom_description_prompt / custom_summary_prompt from old configs are ignored.
    legacy_caption = normalize_custom_prompt_text(raw_remote_vlm.get("custom_caption_prompt", ""))
    remote_vlm["custom_tag_prompt"] = normalize_custom_prompt_text(
        raw_remote_vlm.get("custom_tag_prompt", "") or legacy_caption
    )
    remote_vlm["custom_motion_prompt"] = normalize_custom_prompt_text(
        raw_remote_vlm.get("custom_motion_prompt", "")
    )
    remote_vlm["custom_caption_prompt"] = remote_vlm["custom_tag_prompt"]
    remote_vlm["prompt"] = resolve_caption_prompt(remote_vlm)
    try:
        remote_vlm["timeout_sec"] = max(5.0, float(raw_remote_vlm.get("timeout_sec", remote_vlm["timeout_sec"])))
    except (TypeError, ValueError):
        remote_vlm["timeout_sec"] = float(DEFAULT_REMOTE_VLM_CONFIG["timeout_sec"])
    try:
        remote_vlm["max_tokens"] = max(16, min(4096, int(raw_remote_vlm.get("max_tokens", remote_vlm["max_tokens"]))))
    except (TypeError, ValueError):
        remote_vlm["max_tokens"] = int(DEFAULT_REMOTE_VLM_CONFIG["max_tokens"])
    remote_vlm["disable_thinking"] = bool(raw_remote_vlm.get("disable_thinking", False))
    remote_vlm["response_format_json"] = bool(raw_remote_vlm.get("response_format_json", False))
    if isinstance(raw_remote_vlm.get("extra_body"), dict):
        remote_vlm["extra_body"] = dict(raw_remote_vlm["extra_body"])
    try:
        remote_vlm["concurrency"] = max(1, min(4, int(raw_remote_vlm.get("concurrency", remote_vlm.get("concurrency", 2)))))
    except (TypeError, ValueError):
        remote_vlm["concurrency"] = int(DEFAULT_REMOTE_VLM_CONFIG["concurrency"])
    mode, preset = resolve_remote_vlm_provider_settings(raw_remote_vlm)
    remote_vlm["provider_mode"] = mode
    remote_vlm["provider_preset"] = preset
    if mode == REMOTE_VLM_MODE_CLOUD and "concurrency" not in raw_remote_vlm:
        remote_vlm["concurrency"] = max(int(remote_vlm.get("concurrency", 2) or 2), 3)
        remote_vlm["concurrency"] = min(4, int(remote_vlm["concurrency"]))
    if preset != REMOTE_VLM_PRESET_CUSTOM:
        defaults = get_remote_vlm_preset_defaults(preset)
        if defaults.get("base_url"):
            # Prefer the preset endpoint unless the user explicitly overrode base_url
            # while staying on a named preset (legacy configs may still store defaults).
            raw_base = str(raw_remote_vlm.get("base_url", "") or "").strip()
            if not raw_base or raw_base == str(DEFAULT_REMOTE_VLM_CONFIG.get("base_url") or "").strip():
                remote_vlm["base_url"] = defaults["base_url"]
            else:
                remote_vlm["base_url"] = raw_base
        raw_model = str(raw_remote_vlm.get("model", "") or "").strip()
        if raw_model:
            remote_vlm["model"] = raw_model
        elif defaults.get("model"):
            remote_vlm["model"] = defaults["model"]

    if _uses_dashscope_endpoint(str(remote_vlm.get("base_url") or ""), str(remote_vlm.get("provider_preset") or "")):
        remote_vlm["model"] = migrate_dashscope_vlm_model(str(remote_vlm.get("model") or ""))

    remote_vlm["api_keys"] = normalize_remote_vlm_api_keys(raw_remote_vlm.get("api_keys"))
    return remote_vlm


def build_remote_vlm_auth_headers(settings: Mapping[str, Any]) -> dict[str, str]:
    api_key = get_active_remote_vlm_api_key(settings)
    if not api_key:
        return {}
    return {"Authorization": f"Bearer {api_key}"}

DEFAULT_UNDERSTANDING_CONFIG = {
    "active_profile": "vision_baseline_v1",
    "profiles": list(DEFAULT_UNDERSTANDING_PROFILES),
    "remote_vlm": dict(DEFAULT_REMOTE_VLM_CONFIG),
    "remote_llm": {},
    "remote_asr": {},
}


class UnderstandingManifestError(ValueError):
    """Raised when an understanding manifest fails validation."""


def _require_mapping(value: object, field_name: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise UnderstandingManifestError(f"{field_name} must be an object")
    return dict(value)


def _require_text(value: object, field_name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise UnderstandingManifestError(f"{field_name} is required")
    return text


def _read_json_file(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise UnderstandingManifestError(f"{path}: manifest root must be a JSON object")
    return payload


def validate_component_manifest(
    manifest: Mapping[str, Any],
    *,
    component_dir: str | None = None,
) -> dict[str, Any]:
    data = _require_mapping(manifest, "manifest")
    kind = _require_text(data.get("kind"), "kind")
    if kind != UNDERSTANDING_COMPONENT_KIND:
        raise UnderstandingManifestError(f"kind must be {UNDERSTANDING_COMPONENT_KIND!r}, got {kind!r}")

    manifest_version = data.get("manifest_version")
    try:
        if int(manifest_version) != UNDERSTANDING_MANIFEST_VERSION:
            raise UnderstandingManifestError(
                f"manifest_version must be {UNDERSTANDING_MANIFEST_VERSION}, got {manifest_version!r}"
            )
    except (TypeError, ValueError) as exc:
        raise UnderstandingManifestError("manifest_version must be an integer") from exc

    modality = normalize_enum_value(UnderstandingModality, data.get("modality"), "modality")
    task = normalize_enum_value(UnderstandingTask, data.get("task"), "task")
    model_id = _require_text(data.get("model_id"), "model_id")
    component_id = _require_text(data.get("id"), "id")
    expected_id = build_component_id(modality, task, model_id)
    if component_id != expected_id:
        raise UnderstandingManifestError(f"id must be {expected_id!r}, got {component_id!r}")

    install_relpath = _require_text(data.get("install_relpath"), "install_relpath").replace("\\", "/")
    expected_relpath = build_component_install_relpath(modality, task, model_id).replace("\\", "/")
    if install_relpath != expected_relpath:
        raise UnderstandingManifestError(
            f"install_relpath must be {expected_relpath!r}, got {install_relpath!r}"
        )

    normalize_enum_value(UnderstandingInputKind, data.get("input_kind"), "input_kind")
    normalize_enum_value(UnderstandingOutputKind, data.get("output_kind"), "output_kind")

    engine = _require_mapping(data.get("engine"), "engine")
    _require_text(engine.get("registry_key"), "engine.registry_key")

    required_files = data.get("required_files")
    delivery = str(data.get("delivery", "local") or "local").strip().lower()
    if not isinstance(required_files, list):
        raise UnderstandingManifestError("required_files must be a list")
    normalized_required = [_require_text(name, f"required_files[{index}]") for index, name in enumerate(required_files)]
    if delivery != "remote" and not normalized_required:
        raise UnderstandingManifestError("required_files must be a non-empty list")

    if component_dir:
        missing = [
            name
            for name in normalized_required
            if not os.path.isfile(os.path.join(component_dir, name))
            or os.path.getsize(os.path.join(component_dir, name)) <= 0
        ]
        if missing:
            raise UnderstandingManifestError(
                f"missing required files under {component_dir}: {', '.join(missing)}"
            )

    return dict(data)


def validate_profile_manifest(
    manifest: Mapping[str, Any],
    *,
    profile_dir: str | None = None,
) -> dict[str, Any]:
    data = _require_mapping(manifest, "manifest")
    kind = _require_text(data.get("kind"), "kind")
    if kind != UNDERSTANDING_PROFILE_KIND:
        raise UnderstandingManifestError(f"kind must be {UNDERSTANDING_PROFILE_KIND!r}, got {kind!r}")

    manifest_version = data.get("manifest_version")
    try:
        if int(manifest_version) != UNDERSTANDING_MANIFEST_VERSION:
            raise UnderstandingManifestError(
                f"manifest_version must be {UNDERSTANDING_MANIFEST_VERSION}, got {manifest_version!r}"
            )
    except (TypeError, ValueError) as exc:
        raise UnderstandingManifestError("manifest_version must be an integer") from exc

    profile_id = _require_text(data.get("id"), "id")
    install_relpath = _require_text(data.get("install_relpath"), "install_relpath").replace("\\", "/")
    expected_relpath = f"profiles/{profile_id}"
    if install_relpath != expected_relpath:
        raise UnderstandingManifestError(
            f"install_relpath must be {expected_relpath!r}, got {install_relpath!r}"
        )

    requires = _require_mapping(data.get("requires"), "requires")
    components = requires.get("components")
    if not isinstance(components, list) or not components:
        raise UnderstandingManifestError("requires.components must be a non-empty list")
    for index, component_id in enumerate(components):
        _require_text(component_id, f"requires.components[{index}]")

    optional_components = requires.get("optional_components", [])
    if optional_components is None:
        optional_components = []
    if not isinstance(optional_components, list):
        raise UnderstandingManifestError("requires.optional_components must be a list")
    for index, component_id in enumerate(optional_components):
        _require_text(component_id, f"requires.optional_components[{index}]")

    pipeline = data.get("pipeline")
    if not isinstance(pipeline, list) or not pipeline:
        raise UnderstandingManifestError("pipeline must be a non-empty list")
    for index, step in enumerate(pipeline):
        step_payload = _require_mapping(step, f"pipeline[{index}]")
        _require_text(step_payload.get("step"), f"pipeline[{index}].step")
        _require_text(step_payload.get("component"), f"pipeline[{index}].component")

    if profile_dir and profile_id != os.path.basename(os.path.normpath(profile_dir)):
        raise UnderstandingManifestError(
            f"profile id {profile_id!r} does not match directory {profile_dir!r}"
        )

    return dict(data)


def normalize_understanding_config(config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    cfg = dict(config or load_config())
    raw_understanding = cfg.get("understanding")
    if not isinstance(raw_understanding, dict):
        raw_understanding = {}

    profiles = raw_understanding.get("profiles")
    if not isinstance(profiles, list) or not profiles:
        profiles = copy.deepcopy(DEFAULT_UNDERSTANDING_PROFILES)

    normalized_profiles = []
    seen_ids: set[str] = set()
    for item in profiles:
        if not isinstance(item, dict):
            continue
        profile_id = str(item.get("id", "") or "").strip()
        if not profile_id or profile_id in seen_ids:
            continue
        profile_dir = str(item.get("profile_dir", "") or profile_id).strip() or profile_id
        normalized_profiles.append(
            {
                "id": profile_id,
                "display_name": str(item.get("display_name", "") or profile_id).strip() or profile_id,
                "profile_dir": profile_dir,
                "enabled": bool(item.get("enabled", True)),
            }
        )
        seen_ids.add(profile_id)

    if not normalized_profiles:
        normalized_profiles = copy.deepcopy(DEFAULT_UNDERSTANDING_PROFILES)

    active_profile = str(raw_understanding.get("active_profile", "") or "").strip()
    if not active_profile:
        active_profile = normalized_profiles[0]["id"]
    if not any(item["id"] == active_profile for item in normalized_profiles):
        active_profile = normalized_profiles[0]["id"]

    raw_remote_vlm = raw_understanding.get("remote_vlm")
    remote_vlm = finalize_remote_vlm_settings(raw_remote_vlm)
    from src.services.llm_settings import DEFAULT_REMOTE_LLM_CONFIG, finalize_remote_llm_settings

    remote_llm = finalize_remote_llm_settings(raw_understanding.get("remote_llm"))
    from src.services.asr_settings import DEFAULT_REMOTE_ASR_CONFIG, finalize_remote_asr_settings

    remote_asr = finalize_remote_asr_settings(raw_understanding.get("remote_asr"))
    raw_qc = raw_understanding.get("recap_match_qc")
    if not isinstance(raw_qc, dict):
        raw_qc = {}

    def _qc_float(value, default: float) -> float:
        try:
            score = float(value)
        except (TypeError, ValueError):
            score = float(default)
        return min(0.95, max(0.05, score))

    # Keep defaults aligned with recap_service.MATCH_WEAK_SCORE(_INSERT).
    recap_match_qc = {
        "weak": _qc_float(raw_qc.get("weak"), 0.42),
        "weak_insert": _qc_float(raw_qc.get("weak_insert"), 0.36),
    }

    understanding = {
        "active_profile": active_profile,
        "profiles": normalized_profiles,
        "remote_vlm": remote_vlm,
        "remote_llm": remote_llm or dict(DEFAULT_REMOTE_LLM_CONFIG),
        "remote_asr": remote_asr or dict(DEFAULT_REMOTE_ASR_CONFIG),
        "recap_match_qc": recap_match_qc,
    }
    cfg["understanding"] = understanding
    return cfg


def ensure_understanding_config(config: Mapping[str, Any] | None = None, *, persist: bool = False) -> dict[str, Any]:
    normalized = normalize_understanding_config(config)
    if persist:
        save_config(normalized)
    return normalized


def get_understanding_profiles(config: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    return list(normalize_understanding_config(config)["understanding"]["profiles"])


def get_active_understanding_profile_id(config: Mapping[str, Any] | None = None) -> str:
    return str(normalize_understanding_config(config)["understanding"]["active_profile"])


def _resolve_model_dir(model_dir: str | None) -> str:
    resolved = str(model_dir or get_configured_model_dir() or "").strip()
    if not resolved:
        raise ValueError("model_dir is not configured")
    return os.path.normpath(resolved)


def discover_component_manifest_paths(model_dir: str | None = None) -> list[str]:
    components_root = get_understanding_components_root(model_dir)
    if not os.path.isdir(components_root):
        return []
    found: list[str] = []
    for current_root, _dirs, files in os.walk(components_root):
        if UNDERSTANDING_MANIFEST_FILENAME in files:
            found.append(os.path.join(current_root, UNDERSTANDING_MANIFEST_FILENAME))
    return sorted(found)


def scan_understanding_components(model_dir: str | None = None) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for manifest_path in discover_component_manifest_paths(model_dir):
        component_dir = os.path.dirname(manifest_path)
        entry: dict[str, Any] = {
            "manifest_path": manifest_path,
            "component_dir": component_dir,
            "installed": False,
            "missing_files": [],
            "error": "",
        }
        try:
            manifest = _read_json_file(manifest_path)
            validated = validate_component_manifest(manifest, component_dir=component_dir)
            entry.update(
                {
                    "id": validated["id"],
                    "modality": validated["modality"],
                    "task": validated["task"],
                    "model_id": validated["model_id"],
                    "display_name": validated.get("display_name", validated["id"]),
                    "installed": True,
                    "manifest": validated,
                }
            )
        except Exception as exc:
            entry["error"] = str(exc)
            try:
                manifest = _read_json_file(manifest_path)
                entry["id"] = str(manifest.get("id", "") or "")
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "src/services/understanding_resource_service.py:manifest_id")
                entry["id"] = ""
        results.append(entry)
    return results


def _iter_builtin_profile_manifest_paths() -> list[str]:
    profiles_root = get_builtin_profiles_dir()
    if not os.path.isdir(profiles_root):
        return []
    found: list[str] = []
    for name in sorted(os.listdir(profiles_root)):
        manifest_path = os.path.join(profiles_root, name, PROFILE_MANIFEST_FILENAME)
        if os.path.isfile(manifest_path):
            found.append(manifest_path)
    return found


def _iter_builtin_component_manifest_paths() -> list[str]:
    components_root = get_builtin_components_dir()
    if not os.path.isdir(components_root):
        return []
    found: list[str] = []
    for current_root, _dirs, files in os.walk(components_root):
        if UNDERSTANDING_MANIFEST_FILENAME in files:
            found.append(os.path.join(current_root, UNDERSTANDING_MANIFEST_FILENAME))
    return sorted(found)


def get_remote_vlm_settings(config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    normalized = normalize_understanding_config(config)
    return dict(normalized["understanding"].get("remote_vlm") or DEFAULT_REMOTE_VLM_CONFIG)


def get_remote_vlm_concurrency(config: Mapping[str, Any] | None = None) -> int:
    settings = get_remote_vlm_settings(config)
    try:
        return max(1, min(4, int(settings.get("concurrency", DEFAULT_REMOTE_VLM_CONFIG["concurrency"]))))
    except (TypeError, ValueError):
        return int(DEFAULT_REMOTE_VLM_CONFIG["concurrency"])


def _parse_models_catalog_body(body: bytes) -> list[str]:
    if not body.strip().startswith(b"{"):
        return []
    try:
        payload = json.loads(body.decode("utf-8"))
    except json.JSONDecodeError:
        return []
    model_ids = {
        str(item.get("id", "") or "").strip()
        for item in (payload.get("data") or [])
        if isinstance(item, dict)
    }
    return sorted(model_ids)


def _probe_remote_vlm_light_catalog(
    settings: Mapping[str, Any],
    *,
    base_url: str,
    timeout_sec: float,
) -> dict[str, Any]:
    """Auth check without downloading huge /models JSON (DashScope, SiliconFlow)."""
    import urllib.error
    import urllib.request

    from src.services.cancellable_http import urlopen_read_with_deadline

    request = urllib.request.Request(
        f"{base_url}/models",
        headers={"Accept": "application/json", **build_remote_vlm_auth_headers(settings)},
        method="GET",
    )
    try:
        status, body = urlopen_read_with_deadline(
            request,
            timeout_sec=max(1.0, float(timeout_sec)),
            max_bytes=8192,
        )
    except urllib.error.URLError as exc:
        return {
            "auth_ok": False,
            "reachable": False,
            "error_code": "unreachable",
            "error": str(getattr(exc, "reason", exc) or exc),
            "available_models": [],
            "http_status": 0,
        }
    except TimeoutError:
        return {
            "auth_ok": False,
            "reachable": False,
            "error_code": "timeout",
            "error": f"timed out after {timeout_sec:.0f}s",
            "available_models": [],
            "http_status": 0,
        }

    if status in {401, 403}:
        detail = body.decode("utf-8", errors="replace").strip()
        return {
            "auth_ok": False,
            "reachable": False,
            "error_code": "auth_failed",
            "error": f"HTTP {status}: API Key invalid or unauthorized",
            "available_models": [],
            "http_status": int(status),
            "http_detail": detail[:240],
        }
    if status < 200 or status >= 300:
        detail = body.decode("utf-8", errors="replace").strip()
        return {
            "auth_ok": False,
            "reachable": False,
            "error_code": "http_error",
            "error": f"HTTP {status}: {detail[:240] or 'request failed'}",
            "available_models": [],
            "http_status": int(status),
            "http_detail": detail[:240],
        }

    available_models = _parse_models_catalog_body(body)
    return {
        "auth_ok": True,
        "reachable": True,
        "error_code": "",
        "error": "",
        "available_models": available_models,
        "http_status": int(status),
        "catalog_partial": True,
    }


def _finalize_vlm_probe_with_vision(
    settings: Mapping[str, Any],
    *,
    model: str,
    provider_mode: str,
    catalog: Mapping[str, Any],
    _result,
    vision_probe: bool,
    vision_timeout_sec: float,
) -> dict[str, Any]:
    if not catalog.get("auth_ok"):
        return _result(
            reachable=bool(catalog.get("reachable")),
            model_available=False,
            auth_ok=False,
            error_code=str(catalog.get("error_code", "") or "http_error"),
            error=str(catalog.get("error", "") or "catalog probe failed"),
            http_status=catalog.get("http_status"),
            http_detail=catalog.get("http_detail", ""),
            available_models=list(catalog.get("available_models") or []),
        )

    available_models = list(catalog.get("available_models") or [])
    model_in_catalog = bool(model and model in available_models)
    cloud = normalize_remote_vlm_provider_mode(provider_mode) == REMOTE_VLM_MODE_CLOUD

    if not vision_probe:
        if model_in_catalog or not cloud:
            if model_in_catalog:
                return _result(
                    reachable=True,
                    model_available=True,
                    auth_ok=True,
                    error_code="",
                    error="",
                    available_models=available_models,
                )
            sample = ", ".join(available_models[:8])
            suffix = f" (+{len(available_models) - 8} more)" if len(available_models) > 8 else ""
            return _result(
                reachable=True,
                model_available=False,
                auth_ok=True,
                error_code="model_not_found",
                error=f"model {model!r} not listed by server. Available: {sample}{suffix}".strip(),
                available_models=available_models,
            )
        return _result(
            reachable=True,
            model_available=True,
            model_unlisted=True,
            auth_ok=True,
            error_code="model_unlisted",
            error=f"model {model!r} is not in the server catalog; requests still use this name.",
            available_models=available_models,
        )

    from src.core.understanding.components.remote_vl_caption import probe_remote_vl_vision

    vision = probe_remote_vl_vision(settings, timeout_sec=vision_timeout_sec)
    if vision.get("ok"):
        unlisted = not model_in_catalog
        return _result(
            reachable=True,
            model_available=True,
            auth_ok=True,
            vision_probed=True,
            model_unlisted=unlisted,
            error_code="model_unlisted" if unlisted else "",
            error=(
                f"model {model!r} is not in the account catalog preview, "
                "but a vision probe succeeded; requests will use this name."
            )
            if unlisted
            else "",
            available_models=available_models,
            vision_probe_detail=str(vision.get("detail", "") or ""),
        )

    sample = ", ".join(available_models[:8])
    if len(available_models) > 8:
        sample = f"{sample} (+{len(available_models) - 8})"
    detail = str(vision.get("error", "") or "vision probe failed")
    return _result(
        reachable=True,
        model_available=False,
        auth_ok=True,
        vision_probed=True,
        error_code="vision_probe_failed",
        error=detail,
        available_models=available_models,
        vision_probe_detail=detail,
        catalog_hint=sample,
    )


def probe_remote_vlm(
    config: Mapping[str, Any] | None = None,
    *,
    timeout_sec: float = 3.0,
    vision_probe: bool = False,
    vision_timeout_sec: float | None = None,
) -> dict[str, Any]:
    import urllib.error
    import urllib.request

    settings = get_remote_vlm_settings(config)
    base_url = str(settings.get("base_url", "") or "").strip().rstrip("/")
    model = str(settings.get("model", "") or "").strip()
    provider_mode = normalize_remote_vlm_provider_mode(settings.get("provider_mode", REMOTE_VLM_MODE_LOCAL))
    api_key = get_active_remote_vlm_api_key(settings)
    provider_preset = str(settings.get("provider_preset") or "")

    def _result(**payload: Any) -> dict[str, Any]:
        out = dict(payload)
        out.setdefault("base_url", base_url)
        out.setdefault("configured_model", model)
        out.setdefault("available_models", [])
        return out

    if not base_url:
        return _result(
            reachable=False,
            model_available=False,
            auth_ok=False,
            error_code="base_url_missing",
            error="base_url is not configured",
        )
    if not model:
        return _result(
            reachable=False,
            model_available=False,
            auth_ok=False,
            error_code="model_missing",
            error="model is not configured",
            configured_model="",
        )
    if provider_mode == REMOTE_VLM_MODE_CLOUD and not api_key:
        return _result(
            reachable=False,
            model_available=False,
            auth_ok=False,
            error_code="cloud_api_key_required",
            error="API Key is required for cloud providers",
        )
    if not base_url.endswith("/v1"):
        base_url = f"{base_url}/v1" if not base_url.endswith("/v1/") else base_url.rstrip("/")

    vision_wait = float(vision_timeout_sec if vision_timeout_sec is not None else max(12.0, timeout_sec))

    if _uses_light_vlm_models_catalog(base_url, provider_preset):
        catalog = _probe_remote_vlm_light_catalog(
            settings,
            base_url=base_url,
            timeout_sec=timeout_sec,
        )
        return _finalize_vlm_probe_with_vision(
            settings,
            model=model,
            provider_mode=provider_mode,
            catalog=catalog,
            _result=_result,
            vision_probe=vision_probe,
            vision_timeout_sec=vision_wait,
        )

    request = urllib.request.Request(
        f"{base_url}/models",
        headers={"Accept": "application/json", **build_remote_vlm_auth_headers(settings)},
        method="GET",
    )
    catalog: dict[str, Any]
    try:
        if provider_mode == REMOTE_VLM_MODE_CLOUD:
            from src.services.cancellable_http import urlopen_read_with_deadline

            status, body = urlopen_read_with_deadline(
                request,
                timeout_sec=max(1.0, float(timeout_sec)),
                max_bytes=16384,
            )
            if status in {401, 403}:
                detail = body.decode("utf-8", errors="replace").strip()
                catalog = {
                    "auth_ok": False,
                    "reachable": False,
                    "error_code": "auth_failed",
                    "error": f"HTTP {status}: API Key invalid or unauthorized",
                    "available_models": [],
                    "http_status": int(status),
                    "http_detail": detail[:240],
                }
            elif status < 200 or status >= 300:
                detail = body.decode("utf-8", errors="replace").strip()
                catalog = {
                    "auth_ok": False,
                    "reachable": False,
                    "error_code": "http_error",
                    "error": f"HTTP {status}: {detail[:240] or 'request failed'}",
                    "available_models": [],
                    "http_status": int(status),
                }
            else:
                catalog = {
                    "auth_ok": True,
                    "reachable": True,
                    "error_code": "",
                    "error": "",
                    "available_models": _parse_models_catalog_body(body),
                    "http_status": int(status),
                    "catalog_partial": True,
                }
        else:
            with urllib.request.urlopen(request, timeout=max(1.0, float(timeout_sec))) as response:
                payload = json.loads(response.read().decode("utf-8"))
            model_ids = {
                str(item.get("id", "") or "").strip()
                for item in (payload.get("data") or [])
                if isinstance(item, dict)
            }
            catalog = {
                "auth_ok": True,
                "reachable": True,
                "error_code": "",
                "error": "",
                "available_models": sorted(model_ids),
            }
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace").strip()
        if exc.code in {401, 403}:
            catalog = {
                "auth_ok": False,
                "reachable": False,
                "error_code": "auth_failed",
                "error": f"HTTP {exc.code}: API Key invalid or unauthorized",
                "available_models": [],
                "http_status": int(exc.code),
                "http_detail": detail[:240],
            }
        else:
            catalog = {
                "auth_ok": False,
                "reachable": False,
                "error_code": "http_error",
                "error": f"HTTP {exc.code}: {detail[:240] or exc.reason}",
                "available_models": [],
                "http_status": int(exc.code),
            }
    except urllib.error.URLError as exc:
        catalog = {
            "auth_ok": False,
            "reachable": False,
            "error_code": "unreachable",
            "error": str(getattr(exc, "reason", exc) or exc),
            "available_models": [],
        }
    except TimeoutError:
        catalog = {
            "auth_ok": False,
            "reachable": False,
            "error_code": "timeout",
            "error": f"timed out after {timeout_sec:.0f}s",
            "available_models": [],
        }
    except json.JSONDecodeError as exc:
        catalog = {
            "auth_ok": False,
            "reachable": False,
            "error_code": "invalid_json",
            "error": f"invalid JSON from /models: {exc}",
            "available_models": [],
        }

    return _finalize_vlm_probe_with_vision(
        settings,
        model=model,
        provider_mode=provider_mode,
        catalog=catalog,
        _result=_result,
        vision_probe=vision_probe,
        vision_timeout_sec=vision_wait,
    )


def build_remote_vlm_probe_config(remote_vlm: Mapping[str, Any]) -> dict[str, Any]:
    return {"understanding": {"remote_vlm": dict(remote_vlm or {})}}


def probe_remote_vlm_draft(remote_vlm: Mapping[str, Any], *, timeout_sec: float = 20.0) -> dict[str, Any]:
    return probe_remote_vlm(
        build_remote_vlm_probe_config(remote_vlm),
        timeout_sec=min(8.0, float(timeout_sec)),
        vision_probe=True,
        vision_timeout_sec=max(12.0, float(timeout_sec)),
    )


def load_profile_manifest(profile_id: str, model_dir: str | None = None) -> dict[str, Any]:
    profile_text = str(profile_id or "").strip()
    if not profile_text:
        raise UnderstandingManifestError("profile_id is required")

    installed_path = get_profile_manifest_path(profile_text, model_dir=model_dir)
    if os.path.isfile(installed_path):
        manifest = _read_json_file(installed_path)
        return validate_profile_manifest(manifest, profile_dir=os.path.dirname(installed_path))

    for manifest_path in _iter_builtin_profile_manifest_paths():
        manifest = _read_json_file(manifest_path)
        if str(manifest.get("id", "") or "").strip() == profile_text:
            return validate_profile_manifest(manifest, profile_dir=os.path.dirname(manifest_path))

    raise UnderstandingManifestError(f"profile manifest not found: {profile_text}")


def ensure_understanding_profiles_installed(model_dir: str | None = None) -> list[str]:
    import shutil

    installed: list[str] = []
    resolved_model_dir = _resolve_model_dir(model_dir)
    profiles_root = get_understanding_profiles_root(resolved_model_dir)
    os.makedirs(profiles_root, exist_ok=True)

    for manifest_path in _iter_builtin_profile_manifest_paths():
        manifest = validate_profile_manifest(
            _read_json_file(manifest_path),
            profile_dir=os.path.dirname(manifest_path),
        )
        profile_id = manifest["id"]
        target_dir = get_profile_dir(profile_id, model_dir=resolved_model_dir)
        target_manifest = get_profile_manifest_path(profile_id, model_dir=resolved_model_dir)
        if os.path.isfile(target_manifest):
            try:
                shutil.copy2(manifest_path, target_manifest)
            except OSError as exc:
                logger.warning("Failed to refresh builtin profile manifest %s: %s", target_manifest, exc)
            continue
        source_dir = os.path.dirname(manifest_path)
        if os.path.isdir(target_dir):
            shutil.rmtree(target_dir)
        shutil.copytree(source_dir, target_dir)
        installed.append(profile_id)
    return installed


def ensure_understanding_components_installed(model_dir: str | None = None) -> list[str]:
    import shutil

    installed: list[str] = []
    resolved_model_dir = _resolve_model_dir(model_dir)
    components_root = get_understanding_components_root(resolved_model_dir)
    os.makedirs(components_root, exist_ok=True)

    for manifest_path in _iter_builtin_component_manifest_paths():
        manifest = validate_component_manifest(
            _read_json_file(manifest_path),
            component_dir=os.path.dirname(manifest_path),
        )
        component_id = manifest["id"]
        target_manifest = get_component_manifest_path(component_id, model_dir=resolved_model_dir)
        if os.path.isfile(target_manifest):
            continue
        source_dir = os.path.dirname(manifest_path)
        target_dir = get_component_dir(component_id, model_dir=resolved_model_dir)
        os.makedirs(os.path.dirname(target_dir), exist_ok=True)
        if os.path.isdir(target_dir):
            shutil.rmtree(target_dir)
        shutil.copytree(source_dir, target_dir)
        installed.append(component_id)
    return installed


def get_required_component_ids(profile_manifest: Mapping[str, Any]) -> list[str]:
    requires = _require_mapping(profile_manifest.get("requires"), "requires")
    components = requires.get("components")
    if not isinstance(components, list) or not components:
        raise UnderstandingManifestError("requires.components must be a non-empty list")
    return [_require_text(item, "requires.components") for item in components]


def get_optional_component_ids(profile_manifest: Mapping[str, Any]) -> list[str]:
    requires = _require_mapping(profile_manifest.get("requires"), "requires")
    components = requires.get("optional_components", [])
    if components is None:
        return []
    if not isinstance(components, list):
        raise UnderstandingManifestError("requires.optional_components must be a list")
    return [_require_text(item, "requires.optional_components") for item in components]


def is_component_installed(component_id: str, model_dir: str | None = None) -> bool:
    component_text = str(component_id or "").strip()
    if not component_text:
        return False
    for item in scan_understanding_components(model_dir=model_dir):
        if str(item.get("id", "") or "").strip() == component_text:
            return bool(item.get("installed"))
    return False


def _missing_components_for_ids(
    component_ids: list[str],
    *,
    config: Mapping[str, Any] | None = None,
    model_dir: str | None = None,
    remote_probe: Mapping[str, Any] | None = None,
    check_remote: bool = True,
    scanned_components: list[dict[str, Any]] | None = None,
) -> list[str]:
    components = (
        scanned_components
        if scanned_components is not None
        else scan_understanding_components(model_dir=model_dir)
    )
    installed = {
        str(item.get("id", "") or "").strip()
        for item in components
        if item.get("installed")
    }
    missing = [component_id for component_id in component_ids if component_id not in installed]

    if check_remote:
        probe = remote_probe if remote_probe is not None else probe_remote_vlm(config, timeout_sec=3.0)
        remote_ok = bool(probe.get("reachable")) and bool(probe.get("model_available"))
        if not remote_ok:
            for component_id in component_ids:
                if _component_delivery(component_id, model_dir=model_dir) == "remote" and component_id not in missing:
                    missing.append(component_id)
    return missing


def _component_delivery(component_id: str, model_dir: str | None = None) -> str:
    manifest_path = get_component_manifest_path(component_id, model_dir=model_dir)
    if not os.path.isfile(manifest_path):
        manifest_path = get_builtin_component_manifest_path(component_id) or ""
    if not manifest_path or not os.path.isfile(manifest_path):
        return "local"
    try:
        manifest = validate_component_manifest(_read_json_file(manifest_path))
    except Exception:
        return "local"
    return str(manifest.get("delivery", "local") or "local").strip().lower()


def get_missing_components_for_profile(
    profile_id: str,
    *,
    config: Mapping[str, Any] | None = None,
    model_dir: str | None = None,
    remote_probe: Mapping[str, Any] | None = None,
    check_remote: bool = True,
    scanned_components: list[dict[str, Any]] | None = None,
) -> list[str]:
    profile_manifest = load_profile_manifest(profile_id, model_dir=model_dir)
    required_ids = get_required_component_ids(profile_manifest)
    return _missing_components_for_ids(
        required_ids,
        config=config,
        model_dir=model_dir,
        remote_probe=remote_probe,
        check_remote=check_remote,
        scanned_components=scanned_components,
    )


def get_missing_optional_components_for_profile(
    profile_id: str,
    *,
    config: Mapping[str, Any] | None = None,
    model_dir: str | None = None,
    remote_probe: Mapping[str, Any] | None = None,
    check_remote: bool = False,
    scanned_components: list[dict[str, Any]] | None = None,
) -> list[str]:
    profile_manifest = load_profile_manifest(profile_id, model_dir=model_dir)
    optional_ids = get_optional_component_ids(profile_manifest)
    if not optional_ids:
        return []
    return _missing_components_for_ids(
        optional_ids,
        config=config,
        model_dir=model_dir,
        remote_probe=remote_probe,
        check_remote=check_remote,
        scanned_components=scanned_components,
    )


def get_understanding_resource_status(
    config: Mapping[str, Any] | None = None,
    model_dir: str | None = None,
    *,
    probe_remote: bool = True,
    remote_probe_timeout_sec: float = 3.0,
    install_bootstrap: bool = True,
) -> dict[str, Any]:
    normalized_config = normalize_understanding_config(config)
    active_profile_id = get_active_understanding_profile_id(normalized_config)
    resolved_model_dir = str(model_dir or get_configured_model_dir() or "").strip()

    if probe_remote:
        remote_vlm = probe_remote_vlm(normalized_config, timeout_sec=remote_probe_timeout_sec)
    else:
        remote_vlm = {"skipped": True}

    missing_components: list[str] = []
    optional_missing_components: list[str] = []
    profile_error = ""
    try:
        if install_bootstrap:
            ensure_understanding_profiles_installed(model_dir=resolved_model_dir or None)
            ensure_understanding_components_installed(model_dir=resolved_model_dir or None)
        # Scan once; missing-required / missing-optional / status payload all reuse it.
        components = scan_understanding_components(model_dir=resolved_model_dir or None)
        missing_components = get_missing_components_for_profile(
            active_profile_id,
            config=normalized_config,
            model_dir=resolved_model_dir or None,
            remote_probe=remote_vlm if probe_remote else None,
            check_remote=probe_remote,
            scanned_components=components,
        )
        optional_missing_components = get_missing_optional_components_for_profile(
            active_profile_id,
            config=normalized_config,
            model_dir=resolved_model_dir or None,
            remote_probe=remote_vlm if probe_remote else None,
            check_remote=False,
            scanned_components=components,
        )
    except Exception as exc:
        profile_error = str(exc)
        missing_components = []
        optional_missing_components = []
        components = scan_understanding_components(model_dir=resolved_model_dir or None)

    installed_components = [item["id"] for item in components if item.get("installed")]
    understanding_ready = not profile_error and not missing_components
    return {
        "understanding_ready": understanding_ready,
        "active_understanding_profile": active_profile_id,
        "understanding_root": get_understanding_root(resolved_model_dir) if resolved_model_dir else "",
        "installed_components": installed_components,
        "missing_components": missing_components,
        "optional_missing_components": optional_missing_components,
        "components": components,
        "profile_error": profile_error,
        "remote_vlm": remote_vlm,
    }


def get_active_understanding_profile(config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    normalized_config = normalize_understanding_config(config)
    active_profile_id = get_active_understanding_profile_id(normalized_config)
    profile_manifest = load_profile_manifest(active_profile_id)
    config_profiles = {
        str(item.get("id", "") or "").strip(): item for item in get_understanding_profiles(normalized_config)
    }
    config_entry = dict(config_profiles.get(active_profile_id) or {})
    return {
        "id": active_profile_id,
        "display_name": str(config_entry.get("display_name", "") or profile_manifest.get("display_name", active_profile_id)),
        "profile_dir": str(config_entry.get("profile_dir", "") or active_profile_id),
        "enabled": bool(config_entry.get("enabled", True)),
        "manifest": profile_manifest,
    }
