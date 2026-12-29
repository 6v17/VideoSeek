"""Stdio MCP adapter for the local Agent API.

The desktop app keeps serving HTTP on 127.0.0.1. This process only forwards
seven tools, two resources, and one onboarding prompt. It does not search,
index, or export by itself.

Installed build (recommended)::

    VideoSeek.exe --mcp-stdio
    # alias: VideoSeek.exe --mcp-server

Source checkout::

    python -m src.web.mcp_server

Use Settings → Copy MCP so the fragment matches the running build.
Windows pipes default to the ANSI code page. Protocol bytes are always UTF-8.
"""

from __future__ import annotations

import concurrent.futures
import http.client
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Mapping

SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-06-18")
PROTOCOL_VERSION = SUPPORTED_PROTOCOL_VERSIONS[-1]
_SERVER_NAME = "videoseek"
_MAX_FRAME_ITEMS = 16
_MAX_EXPORT_ITEMS = 64
_MAX_SEARCH_QUERIES = 64
_MAX_WORKERS = 8
_EOF_DRAIN_TIMEOUT_SEC = 2.0
# Desktop accepts the job and returns; indexing continues in the app.
_SYNC_ACCEPT_TIMEOUT_SEC = 60
# add/refresh may scan folders before they accept.
_SCAN_ACCEPT_TIMEOUT_SEC = 180
_TIMELINE_TIMEOUT_HINT = (
    "一条草稿最多 256 段。timeline 输出上限 180 秒，超时返回 engine_busy；"
    "重试前减少 items 或改 output=manifest。"
)
_HEALTH_WAIT_SEC = 20.0
_MSG_API_OFF = (
    "VideoSeek 已在运行，但本机搜索接口没开。"
    "请到设置里把搜索接口选成「本机 Agent API」并保存。"
)
_MSG_HEALTH = "接口在听，健康检查失败。"
_MSG_TIMEOUT = "启动超时，请手动打开 VideoSeek。"
_MSG_TIMEOUT_REQ = "请求超时，桌面端未在限定时间内返回。"
_MSG_OPEN = "请先打开 VideoSeek。"

_PATH_RULE = (
    "video_path 和 library_path 必须原样来自本次对话里更早的工具结果，或用户明确给出的绝对路径。"
    "不要按显示名猜测文件名。写出的文件不要放进已索引的库目录。"
)

_INSTRUCTIONS = (
    "VideoSeek 本机视频检索与剪辑桥（通过 MCP 工具调用，不要用 shell/curl 代替工具）。\n"
    "1. 开始前先读资源 videoseek://status：ready=false 或 sync.in_progress=true 时，"
    "先调 sync_status 确认进度，索引完成前搜索结果可能不完整。\n"
    "2. " + _PATH_RULE + "\n"
    "3. 找镜头用 search：先传 top_k=10~20 粗筛，默认 chunk 模式直接给出起止时间；"
    "确认画面加 return_thumbs=true，确认动作过程用 thumb_mode=strip，"
    "或用 extract_frames 抽高清帧；多句文案用 queries 批量搜。\n"
    "4. 成片默认用 export_timeline 写剪映/达芬奇/Premiere 草稿（长片用 plan）。"
    "只有用户明确要 mp4 文件时才用 export_clips。\n"
    "5. sync_library 只是提交任务到桌面端，返回后用 sync_status 轮询 in_progress 变为 false 再搜索。"
)

_READ_ONLY_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}
_SYNC_ANNOTATIONS = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": False,
    "openWorldHint": False,
}
_WRITE_FILE_ANNOTATIONS = {
    "readOnlyHint": False,
    "destructiveHint": True,
    "idempotentHint": False,
    "openWorldHint": False,
}

_TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_libraries",
        "title": "列出媒体库",
        "description": (
            "列出画面库、库内已索引视频，或字幕库。"
            "先用 kind=libraries 看有哪些库，再用 kind=videos 取 video_path。"
            "字幕用 kind=subtitle_libraries / subtitle_videos。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["libraries", "videos", "subtitle_libraries", "subtitle_videos"],
                },
                "library_path": {"type": "string"},
                "q": {"type": "string"},
                "video_id": {"type": "string"},
                "ready_only": {"type": "boolean"},
                "limit": {"type": "integer"},
                "offset": {"type": "integer"},
            },
            "required": ["kind"],
            "additionalProperties": False,
        },
        "annotations": _READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "sync_library",
        "title": "登记或同步媒体库",
        "description": (
            "登记库或同步索引。library_kind=visual（默认）是画面库，subtitle 是字幕库。"
            "action=add：把已有文件夹登记为库并开始同步；"
            "include：只处理给出的视频文件；refresh：只重扫列表，不索引、不提取字幕；"
            "sync：同步整库，或只同步 video_ids / video_paths。"
            "字幕库的 sync、add、include 会登记后提取还没有字幕的片子，已有字幕会沿用。"
            "四条都是交给桌面开始后就返回，不会等到结束。add 和 refresh 可能要扫盘，比 sync 慢。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["add", "include", "refresh", "sync"]},
                "library_kind": {"type": "string", "enum": ["visual", "subtitle"]},
                "library_path": {"type": "string"},
                "video_paths": {"type": "array", "items": {"type": "string"}},
                "video_ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "annotations": _SYNC_ANNOTATIONS,
    },
    {
        "name": "search",
        "title": "搜索视频镜头",
        "description": (
            "在已索引视频里搜索。一次用 query 或 preset_id。"
            "多句文案放进 queries：每一句各自返回 hits，不会并成一页。"
            "外层的 top_k、return_thumbs、thumb_limit、thumb_max_edge 套到每一句。"
            "不传 mode 就是 chunk，起止原样可用。只要一个时间点才传 frame。"
            "或用 image_folder 把文件夹里的图片各搜一次。"
            "search_kind 为 visual（默认画面）、dialogue（台词）或 tags。"
            "省略 top_k 时由服务端固定窗口返回（300 条），桌面没有可调此项的开关；先传 top_k=10~20 粗筛，确认后再加大。"
            "默认是路径和时间。确认画面时加 return_thumbs=true。"
            "缩略图是图片内容块，不嵌在 JSON；[image N] 标签与对应行一一对应。"
            "默认前 4 个不同镜头，thumb_limit 最多 16。thumb_max_edge 用 160 粗筛或 320。"
            "确认动作过程（转身、倒水、进出画面）时传 thumb_mode=strip：把起点、命中帧、终点"
            "按时间顺序拼成一张图，每格标注秒数（thumb_max_edge 对每格生效）。"
            "标了 duplicate_of_rank 的行不带图。要更大的图再调用 extract_frames。"
            "score 是余弦相似度，不是概率。meta.score_spread.gap 是第 1 条和第 5 条"
            "（不足 5 条则最后一条）的分差，接近 0 表示这一页挤在一起。"
            "默认 dedupe=true：同一镜头只留 rank 最低的一条，并带 same_shot_count。"
            "batch 里每句各自去重、各自返回 hits，不跨句删结果；跨句去重在 export_timeline / manifest 里做。"
            "meta.input / kept / dropped 说明删了几条。dedupe=false 才返回整页原始结果。"
            "每条 hit 带 chunk_len（索引段时长，不含 frame 垫秒）。"
            + _PATH_RULE
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "queries": {
                    "type": "array",
                    "description": "每一句一个对象，各自返回 hits，不并成一页。",
                    "items": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string"},
                            "preset_id": {"type": "string"},
                            "query_type": {"type": "string", "enum": ["text", "image_path"]},
                            "image_path": {"type": "string"},
                            "top_k": {"type": "integer"},
                        },
                    },
                },
                "preset_id": {"type": "string"},
                "query_type": {"type": "string", "enum": ["text", "image_path"]},
                "image_path": {"type": "string"},
                "image_folder": {"type": "string"},
                "search_kind": {"type": "string", "enum": ["visual", "dialogue", "tags"]},
                "top_k": {"type": "integer"},
                "mode": {"type": "string", "enum": ["chunk", "frame"]},
                "min_score": {"type": "number"},
                "search_precision_mode": {"type": "string", "enum": ["fast", "precise"]},
                "match_mode": {"type": "string", "enum": ["exact", "fuzzy", "auto"]},
                "scope": {
                    "type": "object",
                    "properties": {
                        "library_paths": {"type": "array", "items": {"type": "string"}},
                        "video_paths": {"type": "array", "items": {"type": "string"}},
                        "use_saved_scope": {"type": "boolean"},
                    },
                    "additionalProperties": False,
                },
                "text_enhance": {"type": "boolean"},
                "video_discovery_enabled": {"type": "boolean"},
                "preview_anchor_sec": {"type": "number"},
                "locate_anchor_score": {"type": "number"},
                "locate_score_margin": {"type": "number"},
                "return_thumbs": {"type": "boolean"},
                "thumb_max_edge": {"type": "integer"},
                "thumb_limit": {"type": "integer"},
                "thumb_mode": {"type": "string", "enum": ["single", "strip"]},
                "dedupe": {"type": "boolean"},
                "continue_on_error": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "annotations": _READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "extract_frames",
        "title": "抽取视频帧",
        "description": (
            "按 video_path 和 time_sec 抽 JPEG，一次 1 到 16 帧。"
            "video_path 必须来自 search 或 list_libraries。"
            "粗筛确认时传 max_edge: 480，默认 1280。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": _MAX_FRAME_ITEMS,
                    "items": {
                        "type": "object",
                        "properties": {
                            "video_path": {"type": "string"},
                            "time_sec": {"type": "number"},
                            "max_edge": {"type": "integer"},
                        },
                        "required": ["video_path", "time_sec"],
                        "additionalProperties": False,
                    },
                },
                "max_edge": {"type": "integer"},
                "continue_on_error": {"type": "boolean"},
            },
            "required": ["items"],
            "additionalProperties": False,
        },
        "annotations": _READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "export_clips",
        "title": "导出视频片段",
        "description": (
            "把一段落成 mp4 文件。成片不要用这个，改起来麻烦，用 export_timeline 写草稿。"
            "一条可以用 output_dir；多条时每条都要自己的 output_path。"
            "encode_mode 用 copy（快，会贴到前一个关键帧）或 original（切点更准）。"
            "duration_sec 是计划窗口，actual_duration_sec 是成片时长。"
            + _PATH_RULE
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": _MAX_EXPORT_ITEMS,
                    "items": {
                        "type": "object",
                        "properties": {
                            "video_path": {"type": "string"},
                            "start_sec": {"type": "number"},
                            "end_sec": {"type": "number"},
                            "output_path": {"type": "string"},
                            "output_dir": {"type": "string"},
                            "silent": {"type": "boolean"},
                            "encode_mode": {"type": "string", "enum": ["copy", "original"]},
                        },
                        "required": ["video_path", "start_sec", "end_sec"],
                        "additionalProperties": False,
                    },
                },
                "output_dir": {"type": "string"},
                "silent": {"type": "boolean"},
                "encode_mode": {"type": "string", "enum": ["copy", "original"]},
                "continue_on_error": {"type": "boolean"},
            },
            "required": ["items"],
            "additionalProperties": False,
        },
        "annotations": _WRITE_FILE_ANNOTATIONS,
    },
    {
        "name": "export_timeline",
        "title": "导出剪辑时间线",
        "description": (
            "成片默认走这里。把 search 的 chunk 起止原样写成剪映草稿、达芬奇 FCPXML 或 Premiere XML。"
            "长成片优先传 plan：bpm、beats_per_cut、total_sec 和一小池 shots，服务端按拍展开，"
            "不必手写上百条 items。fit_chunk=true 时每刀取 min(chunk_len, 拍长)。"
            "配乐传 audio.path，start_sec 默认 0，铺到成片结尾；文件更短就播到文件结束。"
            "volume 默认 1，fade_out_sec 是结尾淡出。"
            "默认 dedupe=true：按 video_path + 起点（±1 秒）去重，忽略 end；"
            "meta.input / kept / dropped 说明删了几条。dedupe=false 保留原始列表。"
            + _TIMELINE_TIMEOUT_HINT
            + "output=manifest 时只生成清单 JSON，不写剪辑工程。"
            "片段的路径和时间必须来自 search。"
            + _PATH_RULE
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "output": {"type": "string", "enum": ["timeline", "manifest"]},
                "format": {"type": "string", "enum": ["jianying", "fcpxml", "fcp7_xml"]},
                "items": {"type": "array", "items": {"type": "object"}},
                "plan": {
                    "type": "object",
                    "properties": {
                        "bpm": {"type": "number"},
                        "beats_per_cut": {"type": "number"},
                        "total_sec": {"type": "number"},
                        "fit_chunk": {"type": "boolean"},
                        "shots": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "video_path": {"type": "string"},
                                    "start_sec": {"type": "number"},
                                    "end_sec": {"type": "number"},
                                },
                                "required": ["video_path", "start_sec"],
                                "additionalProperties": False,
                            },
                        },
                    },
                    "required": ["bpm", "total_sec", "shots"],
                    "additionalProperties": False,
                },
                "audio": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "start_sec": {"type": "number"},
                        "volume": {"type": "number"},
                        "fade_out_sec": {"type": "number"},
                    },
                    "required": ["path"],
                    "additionalProperties": False,
                },
                "project": {"type": "string"},
                "write_path": {"type": "string"},
                "output_dir": {"type": "string"},
                "drafts_dir": {"type": "string"},
                "draft_name": {"type": "string"},
                "sources": {"type": "array", "items": {"type": "object"}},
                "keep_per_source": {"type": "integer"},
                "dedupe": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "annotations": _WRITE_FILE_ANNOTATIONS,
    },
    {
        "name": "sync_status",
        "title": "查看索引进度",
        "description": (
            "查看当前索引是否就绪、是否正在同步，以及已处理/总数。"
            "sync_library 受理后，用本工具轮询 sync.in_progress 变成 false 再开始搜索。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": _READ_ONLY_ANNOTATIONS,
    },
]

_PROMPTS: list[dict[str, Any]] = [
    {
        "name": "videoseek_quickstart",
        "title": "VideoSeek 搜片与剪辑引导",
        "description": (
            "让 Agent 先检查 VideoSeek 索引状态与搜索预设，"
            "再按你的需求搜画面/台词、确认镜头或导出剪辑时间线。"
        ),
        "arguments": [
            {
                "name": "goal",
                "description": "想找的画面、台词，或想剪成的片子要求（可选）。",
                "required": False,
            }
        ],
    },
]

_RESOURCES: list[dict[str, str]] = [
    {
        "uri": "videoseek://status",
        "name": "status",
        "description": "当前嵌入模型（model/embedding_space）、索引就绪与同步进度、各搜索能力、批量上限和超时。开始搜索前先读一次。",
        "mimeType": "application/json",
    },
    {
        "uri": "videoseek://presets",
        "name": "presets",
        "description": "搜索预设的 id 和名称。要用某个预设时，把 id 传给 search 的 preset_id。",
        "mimeType": "application/json",
    },
]

_SEARCH_FIELDS = (
    "query",
    "preset_id",
    "query_type",
    "image_path",
    "search_kind",
    "top_k",
    "mode",
    "min_score",
    "search_precision_mode",
    "match_mode",
    "scope",
    "text_enhance",
    "video_discovery_enabled",
    "preview_anchor_sec",
    "locate_anchor_score",
    "locate_score_margin",
    "return_thumbs",
    "thumb_max_edge",
    "thumb_limit",
    "thumb_mode",
    "dedupe",
)
_BATCH_FIELDS = (
    "queries",
    "image_folder",
    "search_kind",
    "top_k",
    "mode",
    "min_score",
    "search_precision_mode",
    "video_discovery_enabled",
    "text_enhance",
    "continue_on_error",
    "scope",
    "return_thumbs",
    "thumb_max_edge",
    "thumb_limit",
    "thumb_mode",
    "dedupe",
)


class AgentApiUnreachable(RuntimeError):
    """The desktop Agent API is not accepting connections."""


class RequestCancelled(Exception):
    """The client cancelled this request or closed stdin; do not send a response."""


def _abort_response(response: Any) -> None:
    """Unblock a thread stuck in response.read() on loopback."""
    try:
        sock = getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass


class _CancelToken:
    """Per-request cancellation flag that also aborts an active HTTP read."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._response: Any = None

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def attach(self, response: Any) -> None:
        with self._lock:
            if self._event.is_set():
                _abort_response(response)
                raise RequestCancelled()
            self._response = response

    def detach(self, response: Any) -> None:
        with self._lock:
            if self._response is response:
                self._response = None

    def cancel(self) -> None:
        with self._lock:
            self._event.set()
            response = self._response
            self._response = None
        if response is not None:
            _abort_response(response)


def _raise_if_cancelled(cancel_token: _CancelToken | None) -> None:
    if cancel_token is not None and cancel_token.cancelled:
        raise RequestCancelled()


class AgentHttpClient:
    """Loopback HTTP client. Tests replace request_json."""

    def __init__(self, base_url: str):
        self.base_url = str(base_url).rstrip("/")

    def request_json(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, Any] | None = None,
        body: Mapping[str, Any] | None = None,
        timeout: float = 60,
        recover: bool = True,
        cancel_token: _CancelToken | None = None,
    ) -> tuple[int, Any]:
        _raise_if_cancelled(cancel_token)
        url = self.base_url + path
        if query:
            pairs = []
            for key, value in query.items():
                if value is None:
                    continue
                if isinstance(value, bool):
                    text = "true" if value else "false"
                else:
                    text = str(value)
                pairs.append((key, text))
            if pairs:
                url = url + "?" + urllib.parse.urlencode(pairs)
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(_drop_none(body), ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if cancel_token is not None:
                    cancel_token.attach(response)
                try:
                    raw = response.read()
                    status = int(response.status)
                finally:
                    if cancel_token is not None:
                        cancel_token.detach(response)
        except urllib.error.HTTPError as exc:
            if cancel_token is not None:
                cancel_token.attach(exc)
            try:
                raw = exc.read()
            finally:
                if cancel_token is not None:
                    cancel_token.detach(exc)
            status = int(exc.code)
        except urllib.error.URLError as exc:
            _raise_if_cancelled(cancel_token)
            if not recover:
                raise AgentApiUnreachable(_MSG_OPEN) from exc
            outcome = recover_local_api(self, cancel_token=cancel_token)
            if outcome != "ready":
                raise AgentApiUnreachable(outcome) from exc
            return self.request_json(
                method,
                path,
                query=query,
                body=body,
                timeout=timeout,
                recover=False,
                cancel_token=cancel_token,
            )
        except (TimeoutError, OSError, http.client.HTTPException) as exc:
            _raise_if_cancelled(cancel_token)
            if isinstance(exc, TimeoutError):
                raise AgentApiUnreachable(_MSG_TIMEOUT_REQ) from exc
            raise AgentApiUnreachable(_MSG_HEALTH) from exc
        _raise_if_cancelled(cancel_token)
        if not raw:
            return status, {}
        try:
            return status, json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return status, {"ok": False, "error": {"code": "invalid_response", "message": raw.decode("utf-8", "replace")}}


def default_api_base() -> str:
    explicit = str(os.environ.get("VIDEOSEEK_API_BASE", "") or "").strip()
    if explicit:
        return explicit.rstrip("/")
    host = str(os.environ.get("VIDEOSEEK_AGENT_API_HOST", "127.0.0.1") or "127.0.0.1").strip()
    port = str(os.environ.get("VIDEOSEEK_AGENT_API_PORT", "8765") or "8765").strip()
    return f"http://{host}:{port}"


def repo_root() -> str:
    return str(Path(__file__).resolve().parents[2])


class _LaunchGate:
    """One in-flight launch shared by parallel tools/call requests."""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._running = False
        self._result = ""

    def run(self, start) -> str:
        with self._condition:
            if self._running:
                while self._running:
                    self._condition.wait()
                return self._result
            self._running = True
        try:
            result = start()
        except Exception:
            result = _MSG_OPEN
        with self._condition:
            self._result = result
            self._running = False
            self._condition.notify_all()
        return result


_launch_gate = _LaunchGate()


def recover_local_api(client: AgentHttpClient, *, cancel_token: _CancelToken | None = None) -> str:
    """Return ``ready`` or a message the model can show. Launch at most once at a time."""
    from src.app.instance_lock import read_instance_lock

    _raise_if_cancelled(cancel_token)
    running = read_instance_lock()
    if running is not None:
        if running.get("api_enabled"):
            return _wait_until_healthy(client, cancel_token=cancel_token)
        return _MSG_API_OFF
    return _launch_gate.run(lambda: _launch_and_wait(client, cancel_token=cancel_token))


def _launch_and_wait(client: AgentHttpClient, *, cancel_token: _CancelToken | None = None) -> str:
    _raise_if_cancelled(cancel_token)
    command, workdir = _gui_launch_command()
    kwargs: dict[str, Any] = {"cwd": workdir, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    try:
        subprocess.Popen(command, **kwargs)
    except OSError:
        return _MSG_OPEN
    return _wait_until_healthy(client, cancel_token=cancel_token)


def _wait_until_healthy(client: AgentHttpClient, *, cancel_token: _CancelToken | None = None) -> str:
    deadline = time.monotonic() + _HEALTH_WAIT_SEC
    while time.monotonic() < deadline:
        _raise_if_cancelled(cancel_token)
        try:
            status, payload = client.request_json(
                "GET", "/api/v1/health", timeout=2, recover=False, cancel_token=cancel_token
            )
        except AgentApiUnreachable:
            time.sleep(0.4)
            continue
        if status == 200 and (not isinstance(payload, dict) or payload.get("ok") is not False):
            return "ready"
        return _MSG_HEALTH
    return _MSG_TIMEOUT


def _gui_launch_command() -> tuple[list[str], str]:
    from src.infra.paths import get_app_install_dir, is_standalone_app

    if is_standalone_app():
        return [sys.executable], get_app_install_dir()
    root = repo_root()
    main_py = os.path.join(root, "main.py")
    if os.path.isfile(main_py):
        return [sys.executable, main_py], root
    return [sys.executable], os.path.dirname(os.path.abspath(sys.executable))


def _mcp_client_env() -> dict[str, str]:
    """Env keys written into a client config.

    Cursor merges these onto the system environment. Some clients pass only
    this map. Windows Python then never sees SystemRoot and aborts in hash
    initialization before main(). A short Path is not included: clients that
    merge would replace the inherited Path with it.
    """
    env = {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    if sys.platform != "win32":
        return env
    system_root = str(os.environ.get("SystemRoot") or os.environ.get("SYSTEMROOT") or r"C:\Windows")
    env["SystemRoot"] = system_root
    return env


def cursor_mcp_config() -> dict[str, Any]:
    """Cursor mcp.json fragment. Packaged builds call the exe; source uses Python."""
    from src.infra.paths import get_app_install_dir, is_standalone_app

    client_env = _mcp_client_env()
    if is_standalone_app():
        return {
            "mcpServers": {
                "videoseek": {
                    "command": sys.executable,
                    "args": ["--mcp-stdio"],
                    "cwd": get_app_install_dir(),
                    "env": client_env,
                }
            }
        }
    return {
        "mcpServers": {
            "videoseek": {
                "command": sys.executable,
                "args": ["-m", "src.web.mcp_server"],
                "cwd": repo_root(),
                "env": client_env,
            }
        }
    }


def cursor_mcp_config_text() -> str:
    return json.dumps(cursor_mcp_config(), ensure_ascii=False, indent=2)


class _InflightRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tokens: dict[Any, _CancelToken] = {}

    def register(self, request_id: Any) -> _CancelToken:
        token = _CancelToken()
        with self._lock:
            self._tokens[request_id] = token
        return token

    def unregister(self, request_id: Any, token: _CancelToken) -> None:
        with self._lock:
            if self._tokens.get(request_id) is token:
                self._tokens.pop(request_id, None)

    def cancel(self, request_id: Any) -> None:
        with self._lock:
            token = self._tokens.get(request_id)
        if token is not None:
            token.cancel()

    def cancel_all(self) -> None:
        with self._lock:
            tokens = list(self._tokens.values())
            self._tokens.clear()
        for token in tokens:
            token.cancel()


def _valid_request_id(message: Mapping[str, Any]) -> bool:
    if "id" not in message:
        return True
    request_id = message.get("id")
    return request_id is None or (isinstance(request_id, (str, int)) and not isinstance(request_id, bool))


def _serve_one(
    message: Mapping[str, Any],
    api: AgentHttpClient,
    stdout,
    write_lock: threading.Lock,
    registry: _InflightRegistry,
    token: _CancelToken,
) -> None:
    request_id = message.get("id")
    try:
        response = handle_message(message, api, cancel_token=token)
    except RequestCancelled:
        return
    except Exception as exc:
        response = _rpc_error(request_id, -32603, f"Internal error: {exc}")
    finally:
        registry.unregister(request_id, token)
    if response is not None and not token.cancelled:
        with write_lock:
            if not token.cancelled:
                _write(stdout, response)


def _on_future_done(
    pending: set,
    pending_lock: threading.Lock,
    registry: _InflightRegistry,
    request_id: Any,
    token: _CancelToken,
    future: concurrent.futures.Future,
) -> None:
    registry.unregister(request_id, token)
    with pending_lock:
        pending.discard(future)


def handle_message(
    message: Mapping[str, Any],
    api: AgentHttpClient,
    *,
    cancel_token: _CancelToken | None = None,
) -> dict[str, Any] | None:
    """Return a JSON-RPC response, or None for notifications."""
    if "id" not in message:
        return None
    _raise_if_cancelled(cancel_token)
    request_id = message.get("id")
    method = str(message.get("method") or "")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    try:
        result = _dispatch(method, params, api, cancel_token=cancel_token)
    except AgentApiUnreachable as exc:
        if method == "tools/call":
            result = _tool_error(str(exc))
        else:
            return _rpc_error(request_id, -32000, str(exc))
    except ValueError as exc:
        return _rpc_error(request_id, -32602, str(exc))
    _raise_if_cancelled(cancel_token)
    if result is None:
        return _rpc_error(request_id, -32601, f"Method not found: {method}")
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def serve(api: AgentHttpClient, stdin, stdout) -> None:
    write_lock = threading.Lock()
    pending_lock = threading.Lock()
    pending: set[concurrent.futures.Future] = set()
    registry = _InflightRegistry()
    executor = concurrent.futures.ThreadPoolExecutor(
        max_workers=_MAX_WORKERS, thread_name_prefix="videoseek-mcp"
    )
    try:
        for line in stdin:
            text = str(line).strip()
            if not text:
                continue
            try:
                message = json.loads(text)
            except json.JSONDecodeError:
                with write_lock:
                    _write(stdout, _rpc_error(None, -32700, "Parse error"))
                continue
            if not isinstance(message, dict) or not _valid_request_id(message):
                with write_lock:
                    _write(stdout, _rpc_error(None, -32600, "Invalid request"))
                continue
            if "id" not in message:
                if str(message.get("method") or "") == "notifications/cancelled":
                    params = message.get("params") if isinstance(message.get("params"), dict) else {}
                    registry.cancel(params.get("requestId"))
                continue
            request_id = message.get("id")
            token = registry.register(request_id)
            future = executor.submit(_serve_one, message, api, stdout, write_lock, registry, token)
            with pending_lock:
                if not future.done():
                    pending.add(future)
            future.add_done_callback(
                lambda done, _pending=pending, _lock=pending_lock, _reg=registry, _id=request_id, _tok=token: (
                    _on_future_done(_pending, _lock, _reg, _id, _tok, done)
                )
            )
    finally:
        with pending_lock:
            remaining = list(pending)
        if remaining:
            concurrent.futures.wait(remaining, timeout=_EOF_DRAIN_TIMEOUT_SEC)
        registry.cancel_all()
        executor.shutdown(wait=False, cancel_futures=True)


def _force_utf8_stdio() -> None:
    """MCP clients decode stdin/stdout as UTF-8. Windows pipes do not."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8", newline="\n")
        except (OSError, ValueError):
            continue


def main() -> int:
    _force_utf8_stdio()
    # Plugins add tools and formats. A broken one must not take the server down:
    # the built-in tools still answer.
    try:
        from src.app.plugins import load_plugins

        load_plugins()
    except Exception:
        from src.app.logging_utils import get_logger

        get_logger("mcp_server").exception("MCP server: plugin load failed")
    serve(AgentHttpClient(default_api_base()), sys.stdin, sys.stdout)
    return 0


def _negotiate_protocol_version(requested: Any) -> str:
    text = str(requested or "").strip()
    if text in SUPPORTED_PROTOCOL_VERSIONS:
        return text
    return PROTOCOL_VERSION


def _quickstart_prompt(arguments: Mapping[str, Any]) -> dict[str, Any]:
    goal = str(arguments.get("goal") or "").strip()
    lines = [
        "请作为 VideoSeek 视频检索与剪辑助手开始工作（全程使用 MCP 工具，不要扫盘）：",
        "1. 先读取资源 videoseek://status 和 videoseek://presets，确认索引就绪状态、同步进度和可用搜索预设。",
        "2. 如果索引未就绪或 sync.in_progress=true，用 sync_status 查看进度，并提醒用户等同步完成后再搜。",
        "3. 用 list_libraries（kind=libraries）告诉用户有哪些画面库和字幕库；只报库名、文件名和数量，不要贴绝对路径。",
        "4. " + _PATH_RULE,
        "5. 按需求用 search 搜镜头（先传 top_k=10~20 粗筛，默认 chunk；确认画面加 return_thumbs=true，"
        "确认动作过程用 thumb_mode=strip，高清图用 extract_frames）；"
        "成片用 export_timeline 写草稿，用户明确要 mp4 才用 export_clips。",
    ]
    lines.extend(_plugin_instruction_lines())
    if goal:
        lines.extend(["", f"我的需求：{goal}"])
    else:
        lines.extend(["", "先简要告诉我当前能搜什么、有哪些库，再问我这次想找什么或剪什么。"])
    return {
        "description": "VideoSeek 搜片与剪辑引导",
        "messages": [
            {
                "role": "user",
                "content": {"type": "text", "text": "\n".join(lines)},
            }
        ],
    }


def _dispatch(
    method: str,
    params: Mapping[str, Any],
    api: AgentHttpClient,
    *,
    cancel_token: _CancelToken | None = None,
) -> Any | None:
    if method == "initialize":
        return {
            "protocolVersion": _negotiate_protocol_version(params.get("protocolVersion")),
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"listChanged": False},
                "prompts": {"listChanged": False},
            },
            "serverInfo": {"name": _SERVER_NAME, "version": "1"},
            "instructions": _INSTRUCTIONS + _plugin_instructions(),
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": _tools_payload()}
    if method == "tools/call":
        name = str(params.get("name") or "")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        return _call_tool(name, arguments, api, cancel_token=cancel_token)
    if method == "resources/list":
        return {"resources": _RESOURCES}
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read":
        return _read_resource(str(params.get("uri") or ""), api, cancel_token=cancel_token)
    if method == "prompts/list":
        return {"prompts": _PROMPTS}
    if method == "prompts/get":
        name = str(params.get("name") or "")
        if name != "videoseek_quickstart":
            raise ValueError(f"Unknown prompt: {name}")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        return _quickstart_prompt(arguments)
    return None


def _plugin_instruction_lines() -> list[str]:
    """What plugins want the agent to know about their tools."""
    from src.app.plugins import get_registry

    return [str(text).strip() for text in get_registry().mcp_instructions if str(text).strip()]


def _plugin_instructions() -> str:
    lines = _plugin_instruction_lines()
    return "" if not lines else "\n" + "\n".join(lines)


def _tools_payload() -> list[dict[str, Any]]:
    """Built-in tools, ``export_timeline`` with any plugin formats, then plugin tools."""
    from src.app.plugins import get_registry

    registry = get_registry()
    tools: list[dict[str, Any]] = list(_TOOLS)
    if registry.export_formats:
        tools = []
        for builtin in _TOOLS:
            tool = dict(builtin)
            if tool.get("name") == "export_timeline":
                schema = dict(tool.get("inputSchema") or {})
                properties = dict(schema.get("properties") or {})
                fmt = dict(properties.get("format") or {})
                fmt["enum"] = list(fmt.get("enum") or ["jianying", "fcpxml", "fcp7_xml"]) + list(registry.export_formats)
                extra = "；".join(
                    f"{spec.format}：{spec.description}" for spec in registry.export_formats.values() if spec.description
                )
                if extra:
                    fmt["description"] = (str(fmt.get("description") or "") + " " + extra).strip()
                properties["format"] = fmt
                schema["properties"] = properties
                tool["inputSchema"] = schema
            tools.append(tool)
    tools.extend(spec.spec for spec in registry.mcp_tools.values())
    return tools


def _call_tool(
    name: str,
    arguments: Mapping[str, Any],
    api: AgentHttpClient,
    *,
    cancel_token: _CancelToken | None = None,
) -> dict[str, Any]:
    try:
        status, payload = _invoke_tool(name, arguments, api, cancel_token=cancel_token)
    except AgentApiUnreachable:
        raise
    except ValueError as exc:
        return _tool_error(str(exc))
    failed = status >= 400 or (isinstance(payload, dict) and payload.get("ok") is False)
    return _tool_result(payload, is_error=failed)


def _invoke_tool(
    name: str,
    arguments: Mapping[str, Any],
    api: AgentHttpClient,
    *,
    cancel_token: _CancelToken | None = None,
) -> tuple[int, Any]:
    if name == "list_libraries":
        return _list_libraries(arguments, api, cancel_token=cancel_token)
    if name == "sync_library":
        return _sync_library(arguments, api, cancel_token=cancel_token)
    if name == "search":
        return _search(arguments, api, cancel_token=cancel_token)
    if name == "extract_frames":
        return _extract_frames(arguments, api, cancel_token=cancel_token)
    if name == "export_clips":
        return _export_clips(arguments, api, cancel_token=cancel_token)
    if name == "export_timeline":
        return _export_timeline(arguments, api, cancel_token=cancel_token)
    if name == "sync_status":
        return _sync_status(arguments, api, cancel_token=cancel_token)
    from src.app.plugins import get_registry

    plugin_tool = get_registry().mcp_tools.get(name)
    if plugin_tool is not None:
        return plugin_tool.handler(arguments, api, cancel_token=cancel_token)
    raise ValueError(f"Unknown tool: {name}")


def _list_libraries(
    arguments: Mapping[str, Any], api: AgentHttpClient, *, cancel_token: _CancelToken | None = None
) -> tuple[int, Any]:
    kind = str(arguments.get("kind") or "")
    query = {
        "library_path": arguments.get("library_path"),
        "video_id": arguments.get("video_id"),
        "q": arguments.get("q"),
        "ready_only": arguments.get("ready_only"),
        "limit": arguments.get("limit"),
        "offset": arguments.get("offset"),
    }
    if kind == "libraries":
        return api.request_json("GET", "/api/v1/libraries", timeout=60, cancel_token=cancel_token)
    if kind == "videos":
        return api.request_json("GET", "/api/v1/videos", query=query, timeout=60, cancel_token=cancel_token)
    if kind == "subtitle_libraries":
        return api.request_json("GET", "/api/v1/subtitle-libraries", timeout=60, cancel_token=cancel_token)
    if kind == "subtitle_videos":
        return api.request_json(
            "GET", "/api/v1/subtitle-libraries/videos", query=query, timeout=60, cancel_token=cancel_token
        )
    raise ValueError("kind must be libraries, videos, subtitle_libraries, or subtitle_videos.")


def _sync_library(
    arguments: Mapping[str, Any], api: AgentHttpClient, *, cancel_token: _CancelToken | None = None
) -> tuple[int, Any]:
    action = str(arguments.get("action") or "")
    library_path = arguments.get("library_path")
    video_paths = arguments.get("video_paths")
    video_ids = arguments.get("video_ids")
    kind = str(arguments.get("library_kind") or "visual").strip().lower()
    if kind not in {"visual", "subtitle"}:
        raise ValueError("library_kind must be visual or subtitle.")
    if kind == "subtitle":
        add_path = "/api/v1/subtitle-libraries"
        include_path = "/api/v1/subtitle-libraries/include"
        refresh_path = "/api/v1/subtitle-libraries/refresh"
        sync_path = "/api/v1/subtitle-libraries/sync"
    else:
        add_path = "/api/v1/libraries"
        include_path = "/api/v1/libraries/include"
        refresh_path = "/api/v1/libraries/refresh"
        sync_path = "/api/v1/index/sync"
    if action == "add":
        if not str(library_path or "").strip():
            raise ValueError("add requires library_path.")
        return api.request_json(
            "POST",
            add_path,
            body={"library_path": library_path},
            timeout=_SCAN_ACCEPT_TIMEOUT_SEC,
            cancel_token=cancel_token,
        )
    if action == "include":
        if not isinstance(video_paths, list) or not video_paths:
            raise ValueError("include requires video_paths.")
        return api.request_json(
            "POST",
            include_path,
            body={"video_paths": video_paths},
            timeout=_SYNC_ACCEPT_TIMEOUT_SEC,
            cancel_token=cancel_token,
        )
    if action == "refresh":
        body = {"library_path": library_path} if library_path else {}
        return api.request_json(
            "POST",
            refresh_path,
            body=body,
            timeout=_SCAN_ACCEPT_TIMEOUT_SEC,
            cancel_token=cancel_token,
        )
    if action == "sync":
        return api.request_json(
            "POST",
            sync_path,
            body={"library_path": library_path, "video_ids": video_ids, "video_paths": video_paths},
            timeout=_SYNC_ACCEPT_TIMEOUT_SEC,
            cancel_token=cancel_token,
        )
    raise ValueError("action must be add, include, refresh, or sync.")


def _search(
    arguments: Mapping[str, Any], api: AgentHttpClient, *, cancel_token: _CancelToken | None = None
) -> tuple[int, Any]:
    thumb_mode = arguments.get("thumb_mode")
    if thumb_mode is not None and str(thumb_mode).strip().lower() not in {"single", "strip"}:
        raise ValueError("thumb_mode must be single or strip.")
    queries = arguments.get("queries")
    image_folder = arguments.get("image_folder")
    batch = bool(image_folder) or isinstance(queries, list)
    if batch:
        if queries is not None and not isinstance(queries, list):
            raise ValueError("queries must be a list.")
        if isinstance(queries, list) and len(queries) > _MAX_SEARCH_QUERIES:
            raise ValueError(f"queries exceeds {_MAX_SEARCH_QUERIES}.")
        if not queries and not image_folder:
            raise ValueError("batch search needs queries or image_folder.")
        if arguments.get("query") or arguments.get("preset_id"):
            raise ValueError("use queries for a batch, or query / preset_id for one search.")
        body = {key: arguments.get(key) for key in _BATCH_FIELDS}
        return api.request_json(
            "POST", "/api/v1/search/batch", body=body, timeout=1200, cancel_token=cancel_token
        )
    if not any(arguments.get(key) for key in ("query", "preset_id", "image_path")):
        raise ValueError("search needs query, preset_id, or image_path.")
    body = {key: arguments.get(key) for key in _SEARCH_FIELDS}
    return api.request_json("POST", "/api/v1/search", body=body, timeout=600, cancel_token=cancel_token)


def _extract_frames(
    arguments: Mapping[str, Any], api: AgentHttpClient, *, cancel_token: _CancelToken | None = None
) -> tuple[int, Any]:
    items = arguments.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("items must contain 1 to 16 frames.")
    if len(items) > _MAX_FRAME_ITEMS:
        raise ValueError(f"items exceeds {_MAX_FRAME_ITEMS}.")
    for item in items:
        if not isinstance(item, dict) or not str(item.get("video_path") or "").strip():
            raise ValueError("each frame needs video_path and time_sec.")
        if item.get("time_sec") is None:
            raise ValueError("each frame needs video_path and time_sec.")
    if len(items) == 1:
        one = dict(items[0])
        if one.get("max_edge") is None and arguments.get("max_edge") is not None:
            one["max_edge"] = arguments.get("max_edge")
        return api.request_json(
            "POST", "/api/v1/frames/extract", body=one, timeout=120, cancel_token=cancel_token
        )
    body = {
        "items": items,
        "max_edge": arguments.get("max_edge"),
        "continue_on_error": arguments.get("continue_on_error", True),
    }
    return api.request_json(
        "POST", "/api/v1/frames/extract/batch", body=body, timeout=120, cancel_token=cancel_token
    )


def _export_clips(
    arguments: Mapping[str, Any], api: AgentHttpClient, *, cancel_token: _CancelToken | None = None
) -> tuple[int, Any]:
    items = arguments.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("items must contain at least one clip.")
    if len(items) > _MAX_EXPORT_ITEMS:
        raise ValueError(f"items exceeds {_MAX_EXPORT_ITEMS}.")
    if len(items) == 1:
        item = dict(items[0])
        if not item.get("output_path") and not item.get("output_dir"):
            item["output_dir"] = arguments.get("output_dir")
        if arguments.get("silent") is not None and item.get("silent") is None:
            item["silent"] = arguments.get("silent")
        if arguments.get("encode_mode") and not item.get("encode_mode"):
            item["encode_mode"] = arguments.get("encode_mode")
        if not item.get("output_path") and not item.get("output_dir"):
            raise ValueError("a single clip needs output_path or output_dir.")
        return api.request_json(
            "POST", "/api/v1/export/clip", body=item, timeout=1200, cancel_token=cancel_token
        )
    for item in items:
        if not isinstance(item, dict) or not str(item.get("output_path") or "").strip():
            raise ValueError("each clip in a batch needs its own output_path.")
    body = {
        "items": items,
        "silent": arguments.get("silent"),
        "encode_mode": arguments.get("encode_mode"),
        "continue_on_error": arguments.get("continue_on_error", True),
    }
    return api.request_json(
        "POST", "/api/v1/export/clips/batch", body=body, timeout=1200, cancel_token=cancel_token
    )


def _export_timeline(
    arguments: Mapping[str, Any], api: AgentHttpClient, *, cancel_token: _CancelToken | None = None
) -> tuple[int, Any]:
    output = str(arguments.get("output") or "timeline")
    items = arguments.get("items")
    plan = arguments.get("plan")
    has_items = isinstance(items, list) and bool(items)
    has_plan = isinstance(plan, dict) and bool(plan)
    if not has_items and not has_plan:
        raise ValueError("timeline needs items or plan.")
    if output == "manifest":
        if not has_items:
            raise ValueError("manifest output needs items.")
        body = {
            "project": arguments.get("project") or "rough-cut",
            "items": items,
            "sources": arguments.get("sources"),
            "keep_per_source": arguments.get("keep_per_source"),
            "dedupe": arguments.get("dedupe"),
            "write_path": arguments.get("write_path"),
        }
        return api.request_json(
            "POST", "/api/v1/export/manifest", body=body, timeout=45, cancel_token=cancel_token
        )
    if output != "timeline":
        raise ValueError("output must be timeline or manifest.")
    fmt = str(arguments.get("format") or "").strip()
    from src.app.plugins import get_registry

    plugin_format = get_registry().export_format(fmt)
    if fmt not in {"jianying", "fcpxml", "fcp7_xml"} and plugin_format is None:
        known = "jianying, fcpxml, fcp7_xml" + "".join(f", {name}" for name in get_registry().export_formats)
        raise ValueError(f"timeline export needs format: {known}.")
    # A plugin format renders (minutes); the built-ins write a draft file.
    timeout = 200 if plugin_format is None else float(plugin_format.timeout_sec) + 20
    body: dict[str, Any] = {
        "format": fmt,
        "project": arguments.get("project"),
        "write_path": arguments.get("write_path"),
        "output_dir": arguments.get("output_dir"),
        "drafts_dir": arguments.get("drafts_dir"),
        "draft_name": arguments.get("draft_name"),
    }
    if has_plan:
        body["plan"] = plan
    if has_items:
        body["items"] = items
    if arguments.get("audio"):
        body["audio"] = arguments["audio"]
    if "dedupe" in arguments:
        body["dedupe"] = arguments["dedupe"]
    status, payload = api.request_json(
        "POST", "/api/v1/export/timeline", body=body, timeout=timeout, cancel_token=cancel_token
    )
    if _is_engine_busy(status, payload):
        # A plugin format has its own, longer limit; say that one, not the draft's.
        if plugin_format is not None:
            raise ValueError(
                f"{plugin_format.format} 是当场完成的，上限 {float(plugin_format.timeout_sec):g} 秒，"
                "超时返回 engine_busy 并停止；重试前减少 items 或缩短每段。"
            )
        raise ValueError(_TIMELINE_TIMEOUT_HINT)
    return status, payload


def _sync_status(
    _arguments: Mapping[str, Any], api: AgentHttpClient, *, cancel_token: _CancelToken | None = None
) -> tuple[int, Any]:
    status, payload = api.request_json("GET", "/api/v1/health", timeout=60, cancel_token=cancel_token)
    if status < 400 and isinstance(payload, dict):
        slim = _slim_status(payload, api.base_url)
        return status, {
            "ok": slim["ok"],
            "ready": slim["ready"],
            "index_stale": slim["index_stale"],
            "video_count": slim["video_count"],
            "sync": slim["sync"],
        }
    return status, payload


def _read_resource(
    uri: str, api: AgentHttpClient, *, cancel_token: _CancelToken | None = None
) -> dict[str, Any]:
    if uri == "videoseek://status":
        status, payload = api.request_json("GET", "/api/v1/health", timeout=60, cancel_token=cancel_token)
        if status < 400 and isinstance(payload, dict):
            payload = _slim_status(payload, api.base_url)
    elif uri == "videoseek://presets":
        _status, payload = api.request_json(
            "GET", "/api/v1/search/presets", timeout=60, cancel_token=cancel_token
        )
    else:
        raise ValueError(f"Unknown resource: {uri}")
    return {
        "contents": [
            {
                "uri": uri,
                "mimeType": "application/json",
                "text": json.dumps(payload, ensure_ascii=False),
            }
        ]
    }


def _slim_status(payload: Mapping[str, Any], api_base_url: str) -> dict[str, Any]:
    capabilities = payload.get("capabilities") if isinstance(payload.get("capabilities"), dict) else {}
    team = payload.get("team") if isinstance(payload.get("team"), dict) else {}
    base = str(team.get("api_base_url") or "").strip() or api_base_url
    return {
        "ok": payload.get("ok"),
        "api_version": payload.get("api_version"),
        "ready": bool(payload.get("index_ready")),
        "index_stale": bool(payload.get("index_stale")),
        "video_count": payload.get("video_count"),
        "model": payload.get("model"),
        "provider": payload.get("provider"),
        "embedding_space": payload.get("embedding_space"),
        "dimension": payload.get("dimension"),
        "chunk_index_ready": bool(capabilities.get("chunk_search")),
        "dialogue_index_ready": bool(payload.get("dialogue_index_ready")),
        "tag_index_ready": bool(payload.get("tag_index_ready")),
        "frame_search_ready": bool(capabilities.get("frame_search")),
        "text_search_enhance_enabled": bool(payload.get("text_search_enhance_enabled")),
        "sync": {
            "in_progress": bool(payload.get("index_sync_in_progress")),
            "current": payload.get("index_sync_progress_current"),
            "total": payload.get("index_sync_progress_total"),
            "target_library_path": str(payload.get("index_sync_target_library_path") or ""),
            "active_library_path": str(payload.get("index_sync_active_library_path") or ""),
        },
        "limits": {
            "batch_search": payload.get("max_batch_queries"),
            "frames_per_call": payload.get("max_batch_frame_extract"),
            "timeline_clips": payload.get("max_timeline_clips"),
            "timeout_sec": payload.get("search_timeout_sec"),
        },
        "api_base_url": base,
    }


def _is_engine_busy(status: int, payload: Any) -> bool:
    if status != 503 or not isinstance(payload, dict):
        return False
    error = payload.get("error")
    if isinstance(error, dict):
        return str(error.get("code") or "") == "engine_busy"
    return False


def engine_busy(status: int, payload: Any) -> bool:
    """Whether an Agent API answer is a 503 ``engine_busy`` (a timeout). Plugin tools use this."""
    return _is_engine_busy(status, payload)


def _tool_result(payload: Any, *, is_error: bool) -> dict[str, Any]:
    slim, images = _lift_images(payload)
    content: list[dict[str, Any]] = [
        {"type": "text", "text": json.dumps(slim, ensure_ascii=False, indent=2)}
    ]
    for index, (caption, image) in enumerate(images, start=1):
        content.append({"type": "text", "text": caption or f"[image {index}]"})
        content.append(image)
    result: dict[str, Any] = {"content": content}
    if is_error:
        result["isError"] = True
    return result


def _tool_error(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _image_caption(node: Mapping[str, Any], index: int) -> str:
    parts = [f"[image {index}]"]
    if node.get("rank") is not None:
        parts.append(f"rank={node['rank']}")
    if node.get("thumb_time_sec") is not None:
        parts.append(f"thumb_time_sec={node['thumb_time_sec']}")
    elif node.get("time_sec") is not None:
        parts.append(f"time_sec={node['time_sec']}")
    if node.get("thumb_times_sec"):
        parts.append(f"panels={node['thumb_times_sec']}")
    if node.get("start_sec") is not None and node.get("end_sec") is not None:
        parts.append(f"span={node['start_sec']}~{node['end_sec']}s")
    if node.get("video_path"):
        parts.append(str(node["video_path"]))
    return " | ".join(parts)


def _lift_images(payload: Any) -> tuple[Any, list[tuple[str, dict[str, str]]]]:
    images: list[tuple[str, dict[str, str]]] = []

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            copied: dict[str, Any] = {}
            for key, value in node.items():
                if key in {"image_base64", "thumb_base64"} and isinstance(value, str) and value:
                    caption = _image_caption(node, len(images) + 1)
                    images.append(
                        (
                            caption,
                            {
                                "type": "image",
                                "data": value,
                                "mimeType": str(node.get("mime") or "image/jpeg"),
                            },
                        )
                    )
                    copied[key] = f"[image {len(images)}]"
                else:
                    copied[key] = walk(value)
            return copied
        if isinstance(node, list):
            return [walk(item) for item in node]
        return node

    return walk(payload), images


def _drop_none(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _drop_none(item) for key, item in value.items() if item is not None}
    if isinstance(value, list):
        return [_drop_none(item) for item in value]
    return value


def _rpc_error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _write(stdout, payload: Mapping[str, Any]) -> None:
    """Write one JSON-RPC line as UTF-8, ignoring the stream's locale encoding."""
    line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    buffer = getattr(stdout, "buffer", None)
    if buffer is not None:
        buffer.write(line)
        flush = getattr(buffer, "flush", None)
        if callable(flush):
            flush()
        return
    stdout.write(line.decode("utf-8"))
    flush = getattr(stdout, "flush", None)
    if callable(flush):
        flush()


if __name__ == "__main__":
    raise SystemExit(main())
