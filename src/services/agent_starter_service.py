"""Short paste-ready onboarding text for external agents (Cursor, Claude, scripts)."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Tuple

from src.utils import get_resource_path
from src.services.search_skip_ranges import search_skip_ranges_display

# Relative to VideoSeek install / repo root (same layout for dev and Nuitka output).
AGENT_DOC_REL = "docs/for-agents.md"
STARTER_PRESET_SNAPSHOT_LIMIT = 8


def agent_doc_rel_path() -> str:
    return AGENT_DOC_REL


def resolve_full_agent_doc_path() -> Optional[str]:
    """Absolute path when the doc exists beside the app root (exe dir when frozen)."""
    candidate = os.path.normpath(get_resource_path(AGENT_DOC_REL))
    if os.path.isfile(candidate):
        return candidate
    return None


def read_agent_doc_content() -> Optional[str]:
    """Full markdown text of docs/for-agents.md when present beside the install."""
    doc_path = resolve_full_agent_doc_path()
    if not doc_path:
        return None
    with open(doc_path, encoding="utf-8") as handle:
        return handle.read()


def _format_doc_reference(*, locale: str, api_base: str) -> str:
    """One-line pointer to full API doc over HTTP (no disk scan)."""
    lang = "en" if str(locale).lower().startswith("en") else "zh"
    doc_url = f"{api_base}/agent-doc?format=text"
    if lang == "en":
        return (
            f"Before the first search, GET {doc_url} once (§3/§4 fields, §5 playbook) — "
            "do not scan the disk."
        )
    return f"首次搜索前先 GET {doc_url} 一次（§3/§4 字段，§5 playbook）— 勿扫盘。"


def _search_preset_summaries(*, limit: int = STARTER_PRESET_SNAPSHOT_LIMIT) -> Tuple[List[Dict[str, Any]], int]:
    """Compact preset list for paste block (id/name only; full list via GET /search/presets)."""
    try:
        from src.app.config import load_config
        from src.services.search_preset_service import list_presets, resolve_preset_ref_paths

        cfg = load_config()
        presets = list_presets(config=cfg)
    except Exception:
        return [], 0
    total = 0
    summaries: List[Dict[str, Any]] = []
    for item in presets:
        if not isinstance(item, dict):
            continue
        preset_id = str(item.get("id", "") or "").strip()
        if not preset_id:
            continue
        total += 1
        if len(summaries) >= max(1, int(limit)):
            continue
        entry: Dict[str, Any] = {
            "id": preset_id,
            "name": str(item.get("name", "") or "").strip(),
        }
        try:
            ref_count = len(resolve_preset_ref_paths(item, config=cfg))
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "src/services/agent_starter_service.py:preset_ref_count")
            ref_count = 0
        if ref_count > 0:
            entry["image"] = True
        summaries.append(entry)
    return summaries, total


def _build_user_capability_bullets(
    health: Dict[str, Any],
    *,
    preset_total: int = 0,
    locale: str = "zh",
) -> List[str]:
    """Plain-language capability lines for the first reply (≤8 bullets)."""
    lang = "en" if str(locale).lower().startswith("en") else "zh"
    caps = health.get("capabilities") if isinstance(health.get("capabilities"), dict) else {}
    ffmpeg = health.get("ffmpeg") if isinstance(health.get("ffmpeg"), dict) else {}
    bullets: List[str] = []

    if lang == "en":
        if not health.get("index_ready"):
            bullets.append(
                "Index not ready — POST /index/sync to sync existing libraries "
                "(does not add a folder). Results may be incomplete until it finishes."
            )
        elif health.get("index_sync_in_progress"):
            bullets.append("Library sync running — results may be incomplete until it finishes.")
        else:
            n = health.get("video_count")
            bullets.append(
                "Find shots by visual meaning in synced videos"
                + (f" (~{n} entries)." if n is not None else " (text or reference images).")
            )
        search_bits = []
        if caps.get("text_search"):
            search_bits.append("text")
        if caps.get("image_search"):
            search_bits.append("reference images / screenshot folders")
        if search_bits:
            bullets.append(
                f"Search: {' + '.join(search_bits)}; batch up to 64 queries; "
                "YOU set text_enhance true/false on visual text "
                "(multi-route CLIP+RRF, not LLM rewrite; see agent-doc)."
            )
        if caps.get("subtitle_library_discovery"):
            line = "Probe subtitle libraries: GET /subtitle-libraries (+ /videos)."
            if caps.get("subtitle_library_sync"):
                line += (
                    " Sync them like visual libraries: POST /subtitle-libraries, /include, /refresh, /sync."
                    " Poll index_sync_in_progress."
                )
            bullets.append(line)
        if caps.get("dialogue_search"):
            n_dlg = health.get("dialogue_indexed_videos")
            bullets.append(
                "Hard-subtitle search: POST /search with search_kind=dialogue"
                + (f" (~{n_dlg} videos)." if n_dlg is not None else ".")
                + " Optional match_mode=fuzzy."
            )
        if caps.get("tag_search"):
            n_tags = health.get("tag_indexed_videos")
            bullets.append(
                "VLM tag search: POST /search with search_kind=tags"
                + (f" (~{n_tags} videos)." if n_tags is not None else ".")
                + " Optional match_mode=fuzzy. Tags are generated on the Understanding page (Agent does not run VLM)."
            )
        if caps.get("frame_extract"):
            bullets.append(
                "Extract JPEG frames: POST /frames/extract or /frames/extract/batch (≤16, base64)."
            )
        if caps.get("timeline_export"):
            bullets.append(
                "Deliver a cut as a draft: POST /export/timeline "
                "(jianying / fcpxml / fcp7_xml) using the chunk hit start and end; "
                "up to 256 clips. Pass audio.path to lay music from 0 to the end of the cut."
            )
        if caps.get("export_clip") and ffmpeg.get("ffmpeg_available"):
            bullets.append("Write an mp4 file only when the user asks for one.")
        if preset_total:
            bullets.append(
                f"{preset_total} search presets — snapshot shows up to {STARTER_PRESET_SNAPSHOT_LIMIT}; "
                "use GET /search/presets for all."
            )
        bullets.append("Not available: live ASR, plot reasoning, auto narration videos, running VLM tag generation.")
        return bullets[:8]

    if not health.get("index_ready"):
        bullets.append("索引未就绪 — 可 POST /index/sync 同步已有视频库（不新增文件夹），完成前搜索可能不完整。")
    elif health.get("index_sync_in_progress"):
        bullets.append("库正在同步 — 完成前搜索结果可能不完整。")
    else:
        n = health.get("video_count")
        bullets.append(
            "在已同步视频里按画面语义找镜头"
            + (f"（约 {n} 条）。" if n is not None else "（支持文字或参考图）。")
        )
    search_bits = []
    if caps.get("text_search"):
        search_bits.append("文字")
    if caps.get("image_search"):
        search_bits.append("参考图/截图文件夹")
    if search_bits:
        bullets.append(
            f"搜索：{' + '.join(search_bits)}；可一次批量最多 64 条；"
            "画面文搜由你传 text_enhance true/false"
            "（多路 CLIP+RRF，非大模型改写；细节见 agent-doc）。"
        )
    if caps.get("subtitle_library_discovery"):
        line = "探测字幕库：GET /subtitle-libraries（及 /videos）。"
        if caps.get("subtitle_library_sync"):
            line += " 同步方式和画面库一样：POST /subtitle-libraries、/include、/refresh、/sync。轮询 index_sync_in_progress。"
        bullets.append(line)
    if caps.get("dialogue_search"):
        n_dlg = health.get("dialogue_indexed_videos")
        bullets.append(
            "硬字幕/台词检索：POST /search，search_kind=dialogue"
            + (f"（约 {n_dlg} 条视频）。" if n_dlg is not None else "。")
            + " 可选 match_mode=fuzzy。"
        )
    if caps.get("tag_search"):
        n_tags = health.get("tag_indexed_videos")
        bullets.append(
            "VLM 标签检索：POST /search，search_kind=tags"
            + (f"（约 {n_tags} 条视频）。" if n_tags is not None else "。")
            + " 可选 match_mode=fuzzy。标签在理解页生成（Agent 不代跑 VLM）。"
        )
    if caps.get("frame_extract"):
        bullets.append("取帧：POST /frames/extract 或 /frames/extract/batch（≤16，base64）。")
    if caps.get("timeline_export"):
        bullets.append(
            "成片：POST /export/timeline 写剪映、达芬奇或 Premiere 草稿；长片用 plan"
            "（bpm/beats_per_cut/total_sec/shots）展开，一条最多 256 段。配乐传 audio.path。"
        )
    if caps.get("export_clip") and ffmpeg.get("ffmpeg_available"):
        bullets.append("用户明确要一个 mp4 文件时才导出片段。")
    if preset_total:
        bullets.append(
            f"共 {preset_total} 个搜索预设 — 快照最多 {STARTER_PRESET_SNAPSHOT_LIMIT} 个，"
            "全量见 GET /search/presets。"
        )
    bullets.append("不支持：实时 ASR、全库剧情推理、自动解说成片、代跑 VLM 生成标签。")
    return bullets[:8]


def _format_first_reply_instruction(
    health: Dict[str, Any],
    *,
    preset_total: int = 0,
    locale: str = "zh",
) -> str:
    """Tell the agent to explain capabilities to the user in plain language first."""
    lang = "en" if str(locale).lower().startswith("en") else "zh"
    bullets = _build_user_capability_bullets(health, preset_total=preset_total, locale=locale)
    bullet_lines = "\n".join(f"- {line}" for line in bullets)
    if lang == "en":
        return (
            "## First reply to the user (required)\n"
            "Your **first message** must briefly tell the user what you can help with **right now** "
            "(from the snapshot below; do not invent features). Include status, 3–6 example requests, "
            "and limits. Then ask what to find or export. "
            "After that, GET /libraries and report each library name and its video count. "
            "From GET /videos, name files only (the last segment of video_rel_path). "
            "Do not paste absolute paths. "
            "Above 20 videos, report the count and library names only. "
            "Do not walk the disk. Do not search or export until the user names a target.\n"
            f"{bullet_lines}"
        )
    return (
        "## 读完请先告诉用户（必读）\n"
        "**第一条回复**须用通俗中文说明此刻能帮用户做什么（依据下方快照，勿编造）。"
        "含状态、3–6 条需求示例、不能做什么；再问想找/导出什么。"
        "说完用 GET /libraries 报库名和条数。"
        "GET /videos 只报文件名（video_rel_path 的最后一段），不要贴绝对路径。"
        "超过 20 条只报数量和库名。不要 ls/扫盘。"
        "用户没说找什么之前，不要搜索或导出。\n"
        f"{bullet_lines}"
    )


def _format_iron_rules(*, locale: str, api_base: str) -> str:
    doc_url = f"{api_base}/agent-doc?format=text"
    if str(locale).lower().startswith("en"):
        return (
            "## Three rules\n"
            "1. **Locate** clips → POST /search or /search/batch only (visual or dialogue).\n"
            "2. **video_path** only from API responses (hits, GET /videos, export) — never ls/find/guess paths.\n"
            f"3. Optional scenarios, retries, manifest, chunk/image modes → GET {doc_url} §5 (non-binding; does not override Policy kernel)."
        )
    return (
        "## 三条铁律\n"
        "1. **找片** → 只用 POST /search 或 /search/batch（画面或台词）。\n"
        "2. **video_path** 只能来自 API 响应（hits、GET /videos、导出等）— 禁止 ls/扫盘/猜路径。\n"
        f"3. 可选场景、无命中重试、manifest、chunk/图搜等 → GET {doc_url} §5（non-binding，不覆盖 Policy kernel）。"
    )


def _format_policy_kernel(*, locale: str, api_base: str) -> str:
    """Compact binding execution preference."""
    lang = "en" if str(locale).lower().startswith("en") else "zh"
    batch_url = f"{api_base}/search/batch"
    if lang == "en":
        return (
            "## Policy kernel (ONLY binding)\n"
            f"1. User gave video files: POST {api_base}/libraries/include (server picks the parent folder; "
            "registers the whole folder; indexes only those files). "
            f"Folder changes: POST {api_base}/libraries/refresh then GET /videos?ready_only=false. "
            f"Whole library: POST {api_base}/index/sync. "
            f"Subtitle library, same four actions: POST {api_base}/subtitle-libraries, /include, /refresh, /sync. "
            "Poll index_sync_in_progress. Never invent a path.\n"
            f"2. DEFAULT: POST {batch_url} with mode omitted, which is chunk. "
            "Search and timeline dedupe default true (meta.input/kept/dropped); "
            "pass dedupe=false for the raw list. "
            "Deliver the cut with POST /export/timeline (jianying, fcpxml, or fcp7_xml) "
            "using each hit start_sec and end_sec as-is. Do not export mp4 files for the cut. "
            "Pass mode=frame only for a single time point. image_folder searches a folder of stills.\n"
            "3. preset_id from snapshot or GET /search/presets; video_path only from API — never guess paths.\n"
            "4. Visual text search: YOU may set text_enhance true/false "
            "(phrase/synonym routes + CLIP pick + RRF; original query outweighs extras; "
            "hits within 2s collapse; score stays a similarity; not plot LLM; "
            "check meta.text_enhance_applied). "
            "Snapshot text_search_enhance_enabled is the default when text_enhance is omitted; "
            "false does not mean the feature is missing. "
            "min_score is an absolute similarity for visual search and fuzzy subtitles. "
            "0 does not filter.\n"
            "5. Non-default (user must ask): manifest, precise/preview_anchor_sec, intermediate JSON files.\n"
            f"6. Scope: GET {api_base}/libraries / GET {api_base}/videos when needed."
        )
    return (
        "## Policy kernel（唯一 binding）\n"
        f"1. 用户给出视频文件：POST {api_base}/libraries/include（服务端定父目录，整夹登记，只索引这些文件）。"
        f"文件夹有变动：POST {api_base}/libraries/refresh，再 GET /videos?ready_only=false。"
        f"整库：POST {api_base}/index/sync。"
        f"字幕库同样四步：POST {api_base}/subtitle-libraries、/include、/refresh、/sync。"
        "轮询 index_sync_in_progress。禁止猜路径。\n"
        f"2. 默认：POST {batch_url} 不传 mode，就是 chunk。"
        "搜索和成片默认 dedupe=true（meta.input/kept/dropped）；对照原始结果时传 false。"
        "成片用 POST /export/timeline，把命中的 start_sec 和 end_sec 原样写成剪映、达芬奇或 Premiere 草稿。"
        "不要为了成片导出 mp4。只要一个时间点才传 mode=frame。截图文件夹用 image_folder。\n"
        "3. preset_id 来自快照或 GET /search/presets；video_path 只来自 API — 禁止猜路径。\n"
        "4. 画面文搜：由你传 text_enhance true/false"
        "（短语/同义多路 + CLIP 挑选 + RRF；原句优先，2 秒内并成一镜，score 仍是相似度；"
        "非剧情大模型；看 meta.text_enhance_applied）。"
        "快照里的 text_search_enhance_enabled 是省略 text_enhance 时的默认，false 不是功能不可用。"
        "画面搜索和字幕模糊匹配的 min_score 都是绝对相似度，0 表示不过滤。\n"
        "5. 非默认（须用户要求）：manifest、precise/preview_anchor_sec、中间 JSON 文件。\n"
        f"6. 缩 scope：GET {api_base}/libraries / GET {api_base}/videos。"
    )


def build_agent_starter_text(
    base_url: str,
    health: Dict[str, Any],
    *,
    locale: str = "zh",
    preset_summaries: Optional[List[Dict[str, Any]]] = None,
    preset_total: Optional[int] = None,
) -> str:
    """Build paste block: first reply + policy + compact snapshot."""
    lang = "en" if str(locale).lower().startswith("en") else "zh"
    base = str(base_url or "").rstrip("/")
    api_base = f"{base}/api/v1" if base else "http://127.0.0.1:8765/api/v1"
    if preset_summaries is None or preset_total is None:
        preset_summaries, preset_total = _search_preset_summaries()

    caps = health.get("capabilities") or {}
    index_ready = bool(health.get("index_ready"))

    if lang == "en":
        intro = (
            "VideoSeek — localhost CLIP visual search + export; "
            "optional dialogue search via search_kind=dialogue when dialogue_index_ready "
            "(match_mode=fuzzy); optional VLM tag search via search_kind=tags when "
            "tag_index_ready (tags from Understanding page; Agent does not run VLM); "
            "YOU control visual text_enhance."
        )
        snapshot_title = "## Instance"
        not_ready = "Index not ready — ask the user to sync in VideoSeek before searching."
    else:
        intro = (
            "VideoSeek — 本机 CLIP 画面搜索 + 导出；"
            "台词检索在 dialogue_index_ready 时用 search_kind=dialogue（可 match_mode=fuzzy）；"
            "标签检索在 tag_index_ready 时用 search_kind=tags（标签在理解页生成，Agent 不代跑 VLM）；"
            "画面文搜由你控制 text_enhance。"
        )
        snapshot_title = "## 当前实例"
        not_ready = "索引未就绪 — 请让用户在 VideoSeek 中同步后再搜索。"

    snapshot: Dict[str, Any] = {
        "api_base": api_base,
        "index_ready": index_ready,
        "index_sync_in_progress": bool(health.get("index_sync_in_progress")),
        "video_count": health.get("video_count"),
        "search_mode_default": health.get("search_mode_default"),
        "capabilities": caps if isinstance(caps, dict) else {},
        "dialogue_index_ready": bool(health.get("dialogue_index_ready")),
        "dialogue_indexed_videos": health.get("dialogue_indexed_videos"),
        "dialogue_match_modes": health.get("dialogue_match_modes") or ["exact", "fuzzy"],
        "tag_index_ready": bool(health.get("tag_index_ready")),
        "tag_indexed_videos": health.get("tag_indexed_videos"),
        "tag_match_modes": health.get("tag_match_modes") or ["exact", "fuzzy"],
        "text_search_enhance_enabled": bool(health.get("text_search_enhance_enabled")),
        "search_skip_ranges": str(health.get("search_skip_ranges") or ""),
        "search_skip_ranges_display": str(
            health.get("search_skip_ranges_display")
            or search_skip_ranges_display(health.get("search_skip_ranges") or "")
        ),
        "search_presets": preset_summaries,
    }
    if preset_total > len(preset_summaries):
        snapshot["search_presets_total"] = preset_total

    parts = [
        intro,
        "",
        _format_first_reply_instruction(health, preset_total=preset_total, locale=locale),
        "",
        _format_doc_reference(locale=locale, api_base=api_base),
        "",
        _format_policy_kernel(locale=locale, api_base=api_base),
        "",
        _format_iron_rules(locale=locale, api_base=api_base),
        "",
        snapshot_title,
        json.dumps(snapshot, ensure_ascii=False, indent=2),
    ]
    if not index_ready:
        parts.extend(["", not_ready])
    elif bool(health.get("index_sync_in_progress")):
        if lang == "en":
            parts.extend(["", "Library sync in progress — results may be incomplete."])
        else:
            parts.extend(["", "库正在同步 — 结果可能暂时不完整。"])
    return "\n".join(parts)


def build_agent_starter_payload(
    base_url: str,
    health: Dict[str, Any],
    *,
    locale: str = "zh",
) -> Dict[str, Any]:
    preset_summaries, preset_total = _search_preset_summaries()
    starter_text = build_agent_starter_text(
        base_url,
        health,
        locale=locale,
        preset_summaries=preset_summaries,
        preset_total=preset_total,
    )
    return {
        "api_version": health.get("api_version", "1"),
        "ok": True,
        "starter_text": starter_text,
        "full_doc_rel": agent_doc_rel_path(),
        "full_doc_path": resolve_full_agent_doc_path(),
        "meta": {
            "locale": "en" if str(locale).lower().startswith("en") else "zh",
            "line_count": starter_text.count("\n") + 1,
            "doc_on_disk": resolve_full_agent_doc_path() is not None,
            "search_preset_count": preset_total,
            "search_preset_snapshot_count": len(preset_summaries),
        },
    }


def build_agent_doc_payload(*, api_version: str = "1") -> Dict[str, Any]:
    doc_rel = agent_doc_rel_path()
    doc_abs = resolve_full_agent_doc_path()
    content = read_agent_doc_content()
    if content is None:
        raise FileNotFoundError(doc_rel)
    return {
        "api_version": api_version,
        "ok": True,
        "content": content,
        "full_doc_rel": doc_rel,
        "full_doc_path": doc_abs,
        "meta": {
            "line_count": content.count("\n") + 1,
            "byte_size": len(content.encode("utf-8")),
            "doc_on_disk": True,
        },
    }
