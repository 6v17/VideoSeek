"""AgentApiService: FastAPI routes and server lifecycle."""

from __future__ import annotations

import asyncio
import hmac
import ipaddress
import json
import os
import secrets
import threading
import time
from typing import Optional

from src.app.logging_utils import get_logger
from src.services.clip_export_service import execute_batch_export_clips, execute_export_clip
from src.services.agent_library_service import (
    list_agent_libraries,
    list_agent_subtitle_libraries,
    list_agent_subtitle_videos,
    list_agent_videos,
)
from src.services.agent_starter_service import build_agent_doc_payload, build_agent_starter_payload
from src.web.server_stop import release_server_thread

from ._fastapi import FastAPI, HTTPException, JSONResponse, PlainTextResponse, Request, _IMPORT_ERROR, uvicorn
from .constants import API_VERSION, DEFAULT_HOST, DEFAULT_PORT
from .errors import (
    ApiRequestRejected,
    IndexNotReadyError,
    SearchEngineBusyError,
    api_error_payload,
    raise_api_error,
)
from .export_ops import _resolve_batch_search_export_timeout_sec, execute_export_manifest
from .health import build_health_payload
from .schemas import (
    AgentBatchExportClipsRequest,
    AgentBatchFrameExtractRequest,
    AgentBatchSearchRequest,
    AgentAddLibraryRequest,
    AgentExportClipRequest,
    AgentIncludeVideosRequest,
    AgentIndexSyncRequest,
    AgentLibraryRefreshRequest,
    AgentFrameExtractRequest,
    AgentManifestRequest,
    AgentSearchRequest,
    AgentTimelineExportRequest,
)
from .search import (
    _resolve_search_timeout_sec,
    execute_agent_batch_search,
    execute_agent_search,
    get_agent_search_preset,
    get_agent_search_telemetry,
    list_agent_search_presets,
)

logger = get_logger("agent_api")

# HTTPException must pass through the route handlers below unchanged: search
# internals raise it for deliberate 4xx codes (e.g. embedding_space_mismatch)
# and the generic except Exception would otherwise downgrade it to 422.
# Empty tuple when FastAPI is unavailable (HTTPException is None) — never matches.
_HTTP_EXCEPTION_TYPES = (HTTPException,) if HTTPException is not None else ()


def _agent_scope_video_ids(body) -> str:
    from src.services.search_scope import format_indexed_video_ids

    scope = getattr(body, "scope", None)
    paths = getattr(scope, "video_paths", None) if scope is not None else None
    return format_indexed_video_ids(paths)


def _video_id_for_log(path: str) -> str:
    from src.services.search_scope import format_indexed_video_ids

    return format_indexed_video_ids([path])

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _test_client_host_allowed() -> bool:
    return str(os.environ.get("VIDEOSEEK_TEST_MODE", "") or "").strip() in {"1", "true", "True", "yes"}


def _host_requires_auth(host: str) -> bool:
    """LAN / wildcard binds need a token; loopback Agent API stays open (docs)."""
    return str(host or "").strip().lower() not in _LOOPBACK_HOSTS


_LOCAL_HOST_NAMES = frozenset({"localhost"})
_WILDCARD_BINDS = frozenset({"0.0.0.0", "::", ""})


def _parse_host_header(value: str) -> tuple[str, int | None]:
    """Return ``(hostname, port)``. An unusable header yields an empty name."""
    text = str(value or "").strip()
    if not text:
        return "", None
    if text.startswith("["):
        end = text.find("]")
        if end < 0:
            return "", None
        name = text[1:end].strip().lower()
        rest = text[end + 1 :]
        if not rest:
            return name, None
        if not rest.startswith(":"):
            return "", None
        port_text = rest[1:]
        if not port_text.isdigit():
            return "", None
        return name, int(port_text)
    if ":" in text:
        name, _, port_text = text.rpartition(":")
        if name and port_text.isdigit():
            return name.strip().lower(), int(port_text)
    return text.lower(), None


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _is_loopback_ip(host: str) -> bool:
    try:
        return bool(ipaddress.ip_address(host).is_loopback)
    except ValueError:
        return False


def host_header_allowed(header: str, bind_host: str, port: int) -> bool:
    """True when ``Host`` is this server, not an arbitrary DNS name.

    Browsers put the name they looked up into ``Host``. A rebinding name can
    resolve to this machine while still saying ``evil.example``. Team clients
    use an IP literal, so names other than localhost are rejected. A wildcard
    bind accepts any IP literal because the packet can arrive on any interface.
    """
    name, header_port = _parse_host_header(header)
    if not name:
        return False
    if header_port is not None and int(header_port) != int(port):
        return False
    # testserver is Starlette's TestClient default, not a name a browser sends.
    if name == "testserver" and _test_client_host_allowed():
        return True
    if name in _LOCAL_HOST_NAMES or _is_loopback_ip(name):
        return True
    bind = str(bind_host or "").strip().lower()
    if bind in _WILDCARD_BINDS:
        return _is_ip_literal(name)
    return name == bind


async def _read_json_body(request: Request):
    """A plugin route's body: parsed JSON, or ``None`` for no body."""
    if request.method in {"GET", "HEAD"}:
        return None
    raw = await request.body()
    if not raw or not raw.strip():
        return None
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise_api_error(400, "invalid_request", f"Invalid JSON body: {exc}")
        return None


class AgentApiService:
    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, *, access_token: str | None = None):
        if _IMPORT_ERROR is not None:
            raise RuntimeError("Missing FastAPI runtime. Install `fastapi` and `uvicorn`.") from _IMPORT_ERROR
        self.host = str(host)
        self.port = int(port)
        self.require_auth = _host_requires_auth(self.host)
        token = str(access_token or "").strip()
        if self.require_auth and not token:
            token = secrets.token_urlsafe(24)
        self.access_token = token
        self._thread: Optional[threading.Thread] = None
        self._server = None
        self._stop_waiter: Optional[threading.Thread] = None
        self._started = threading.Event()
        self._lock = threading.Lock()

        self.app = FastAPI(title="VideoSeek Agent API", version=API_VERSION)
        if self.require_auth:
            self.app.middleware("http")(self._auth_middleware)
        # Registered last so it runs before auth and route handlers.
        self.app.middleware("http")(self._host_middleware)
        self._register_exception_handlers()
        self.app.get("/api/v1/health")(self._health)
        self.app.get("/api/v1/agent-starter")(self._agent_starter)
        self.app.get("/api/v1/agent-doc")(self._agent_doc)
        self.app.get("/api/v1/libraries")(self._libraries)
        self.app.post("/api/v1/libraries")(self._add_library)
        self.app.post("/api/v1/libraries/include")(self._include_videos)
        self.app.post("/api/v1/libraries/refresh")(self._refresh_libraries)
        self.app.post("/api/v1/index/sync")(self._index_sync)
        self.app.get("/api/v1/libraries/videos")(self._library_videos)
        self.app.get("/api/v1/videos")(self._videos)
        self.app.get("/api/v1/subtitle-libraries")(self._subtitle_libraries)
        self.app.post("/api/v1/subtitle-libraries")(self._add_subtitle_library)
        self.app.post("/api/v1/subtitle-libraries/include")(self._include_subtitle_videos)
        self.app.post("/api/v1/subtitle-libraries/refresh")(self._refresh_subtitle_libraries)
        self.app.post("/api/v1/subtitle-libraries/sync")(self._subtitle_sync)
        self.app.get("/api/v1/subtitle-libraries/videos")(self._subtitle_library_videos)
        self.app.get("/api/v1/search/presets")(self._search_presets)
        self.app.get("/api/v1/search/presets/{preset_id}")(self._search_preset_detail)
        self.app.post("/api/v1/search")(self._search)
        self.app.post("/api/v1/search/batch")(self._search_batch)
        self.app.get("/api/v1/search/telemetry")(self._search_telemetry)
        self.app.post("/api/v1/frames/extract")(self._frames_extract)
        self.app.post("/api/v1/frames/extract/batch")(self._frames_extract_batch)
        self.app.post("/api/v1/export/manifest")(self._export_manifest)
        self.app.post("/api/v1/export/timeline")(self._export_timeline)
        self.app.post("/api/v1/export/clip")(self._export_clip)
        self.app.post("/api/v1/export/clips/batch")(self._export_clips_batch)
        self._register_plugin_routes()

    def _register_plugin_routes(self) -> None:
        """Endpoints plugins registered: same host/auth middleware as the built-ins."""
        from src.app.plugins import get_registry

        for spec in get_registry().api_routes:
            register = getattr(self.app, spec.method.lower(), None)
            if register is None:
                raise RuntimeError(f"Agent API cannot register {spec.method} {spec.path}")
            register(spec.path)(self._make_plugin_route(spec))

    def _make_plugin_route(self, spec):
        async def endpoint(request: Request):
            body = await _read_json_body(request)
            stop = threading.Event() if spec.cancellable else None
            # ``body`` only reaches work when there is one: a GET handler takes path parameters alone.
            work_args = {**({"body": body} if body is not None else {}), **dict(request.path_params)}
            if spec.cancellable:
                work_args["should_stop"] = stop.is_set
            return await self.run_local_work(
                spec.work, timeout=spec.timeout_sec, stop=stop, local_only=spec.local_only, **work_args
            )

        endpoint.__name__ = "_plugin_" + "".join(ch if ch.isalnum() else "_" for ch in spec.path)
        return endpoint

    async def run_local_work(self, work, *, timeout: float = 30.0, stop=None, local_only: bool = True, **kwargs):
        """Run a plugin's blocking ``work`` off the event loop with this API's error mapping.

        Loopback only by default. A refusal raised as ``ApiRequestRejected`` keeps
        its status and code; a ``ValueError`` is a bad request. On timeout ``stop``
        is set so the work can end, and the client sees 503 ``engine_busy``.
        """
        if local_only and self.require_auth:
            raise_api_error(403, "local_only", "This endpoint answers on the loopback Agent API only.")
        started = time.perf_counter()
        try:
            payload = await asyncio.wait_for(asyncio.to_thread(work, **kwargs), timeout=float(timeout))
        except asyncio.TimeoutError:
            if stop is not None:
                stop.set()
            raise_api_error(503, "engine_busy", f"The request timed out after {float(timeout):g} seconds.")
        except ApiRequestRejected as exc:
            raise_api_error(exc.status_code, exc.code, exc.message, exc.extra)
        except ValueError as exc:
            raise_api_error(400, "invalid_request", str(exc))
        except Exception as exc:
            logger.exception("Agent plugin request failed.")
            raise_api_error(500, "failed", str(exc))

        if not isinstance(payload, dict):
            payload = {"result": payload}
        payload.setdefault("meta", {})
        payload["meta"]["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        return JSONResponse(payload)

    def _register_exception_handlers(self):
        from fastapi.exceptions import RequestValidationError

        @self.app.exception_handler(HTTPException)
        async def _handle_http_exception(_request, exc: HTTPException):
            body = exc.detail
            if isinstance(body, dict) and body.get("api_version") and body.get("error"):
                payload = body
            elif isinstance(body, dict) and "error" in body and isinstance(body["error"], dict):
                payload = body
            elif isinstance(body, dict):
                payload = api_error_payload(
                    str(body.get("code") or body.get("error") or "request_failed"),
                    str(body.get("message") or body),
                )
            else:
                payload = api_error_payload("request_failed", str(body))
            return JSONResponse(status_code=exc.status_code, content=payload)

        @self.app.exception_handler(RequestValidationError)
        async def _handle_validation_error(_request, exc: RequestValidationError):
            return JSONResponse(
                status_code=400,
                content=api_error_payload("invalid_request", str(exc.errors())),
            )

    def start(self):
        from .constants import configure_search_concurrency

        self._wait_for_previous_stop()
        configure_search_concurrency()
        with self._lock:
            if self.is_running():
                return
            config = uvicorn.Config(
                self.app,
                host=self.host,
                port=self.port,
                log_level="warning",
                access_log=False,
            )
            self._server = uvicorn.Server(config)
            self._thread = threading.Thread(target=self._run_server, name="AgentApiServer", daemon=True)
            self._thread.start()

        started = False
        for _ in range(30):
            if self._server is not None and getattr(self._server, "started", False):
                started = True
                break
            if self._thread is None or not self._thread.is_alive():
                break
            time.sleep(0.1)
        if not started:
            raise RuntimeError("Agent API server failed to start within 3 seconds.")
        self._started.set()
        logger.info("Agent API listening on http://%s:%s", self.host, self.port)

    def stop(self, *, wait: bool | None = None):
        with self._lock:
            server = self._server
            thread = self._thread
            self._server = None
            self._thread = None
            self._started.clear()

        if server is None:
            return

        server.should_exit = True
        self._stop_waiter = release_server_thread(thread, wait=wait)

    def _wait_for_previous_stop(self) -> None:
        waiter = self._stop_waiter
        if waiter is not None and waiter.is_alive():
            waiter.join(timeout=3.0)
        self._stop_waiter = None

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and self._started.is_set()

    def get_base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def _extract_access_token(self, request: Request) -> str:
        query = str(request.query_params.get("token", "") or "").strip()
        if query:
            return query
        header = str(request.headers.get("x-videoseek-token", "") or "").strip()
        if header:
            return header
        auth = str(request.headers.get("authorization", "") or "").strip()
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return ""

    def _validate_access_token(self, token: str) -> None:
        provided = str(token or "").strip().encode("utf-8")
        expected = str(self.access_token or "").encode("utf-8")
        if not expected or not hmac.compare_digest(provided, expected):
            raise HTTPException(
                status_code=401,
                detail=api_error_payload("unauthorized", "Invalid or missing access token."),
            )

    async def _host_middleware(self, request: Request, call_next):
        if host_header_allowed(request.headers.get("host", ""), self.host, self.port):
            return await call_next(request)
        return JSONResponse(
            status_code=400,
            content=api_error_payload("invalid_host", "Unexpected Host header."),
        )

    async def _auth_middleware(self, request: Request, call_next):
        try:
            self._validate_access_token(self._extract_access_token(request))
        except HTTPException as exc:
            body = exc.detail if isinstance(exc.detail, dict) else api_error_payload(
                "unauthorized", str(exc.detail)
            )
            return JSONResponse(status_code=exc.status_code, content=body)
        return await call_next(request)

    def _run_server(self):
        try:
            self._server.run()
        except Exception:
            logger.exception("Agent API server crashed.")
        finally:
            self._started.clear()

    async def _health(self, mode: Optional[str] = None):
        # Index/library scans are sync and can block the event loop on large libraries.
        return await asyncio.to_thread(build_health_payload, mode=mode)

    async def _agent_starter(self, mode: Optional[str] = None, locale: Optional[str] = None):
        health = await asyncio.to_thread(build_health_payload, mode=mode)
        base_url = f"http://{self.host}:{self.port}"
        return await asyncio.to_thread(
            build_agent_starter_payload,
            base_url,
            health,
            locale=locale or "zh",
        )

    async def _agent_doc(self, format: Optional[str] = None):
        fmt = str(format or "json").strip().lower()
        if fmt not in {"json", "text"}:
            raise_api_error(400, "invalid_request", "format must be json or text")
        try:
            payload = await asyncio.to_thread(build_agent_doc_payload, api_version=API_VERSION)
        except FileNotFoundError as exc:
            raise_api_error(404, "doc_not_found", str(exc))
        except OSError as exc:
            logger.exception("Agent doc read failed.")
            raise_api_error(500, "query_failed", str(exc))
        if fmt == "text":
            return PlainTextResponse(
                payload["content"],
                media_type="text/markdown; charset=utf-8",
                headers={"X-VideoSeek-Doc-Path": str(payload.get("full_doc_path") or "")},
            )
        return payload

    async def _search_presets(self):
        try:
            return await asyncio.to_thread(list_agent_search_presets)
        except Exception as exc:
            logger.exception("Agent preset list failed.")
            raise_api_error(500, "query_failed", str(exc))

    async def _libraries(self):
        try:
            return await asyncio.to_thread(list_agent_libraries)
        except Exception as exc:
            logger.exception("Agent library list failed.")
            raise_api_error(500, "query_failed", str(exc))

    async def _add_library(self, body: AgentAddLibraryRequest):
        from src.services.agent_index_sync import AgentIndexSyncRejected, execute_agent_add_library

        library_path = str(getattr(body, "library_path", "") or "").strip()
        try:
            return await asyncio.to_thread(execute_agent_add_library, library_path)
        except AgentIndexSyncRejected as exc:
            raise_api_error(exc.status_code, exc.code, exc.message)
        except Exception as exc:
            logger.exception("Agent add library failed.")
            raise_api_error(500, "failed", str(exc))

    async def _include_videos(self, body: AgentIncludeVideosRequest):
        from src.services.agent_index_sync import AgentIndexSyncRejected, execute_agent_include_videos

        video_paths = list(getattr(body, "video_paths", None) or [])
        try:
            return await asyncio.to_thread(execute_agent_include_videos, video_paths)
        except AgentIndexSyncRejected as exc:
            raise_api_error(exc.status_code, exc.code, exc.message)
        except Exception as exc:
            logger.exception("Agent include videos failed.")
            raise_api_error(500, "failed", str(exc))

    async def _refresh_libraries(self, body: Optional[AgentLibraryRefreshRequest] = None):
        from src.services.agent_index_sync import AgentIndexSyncRejected, execute_agent_library_refresh

        library_path = str(getattr(body, "library_path", "") or "").strip() or None
        try:
            return await asyncio.to_thread(execute_agent_library_refresh, library_path)
        except AgentIndexSyncRejected as exc:
            raise_api_error(exc.status_code, exc.code, exc.message)
        except Exception as exc:
            logger.exception("Agent library refresh failed.")
            raise_api_error(500, "failed", str(exc))

    async def _index_sync(self, body: Optional[AgentIndexSyncRequest] = None):
        from src.services.agent_index_sync import AgentIndexSyncRejected, execute_agent_index_sync

        library_path = str(getattr(body, "library_path", "") or "").strip() or None
        video_ids = getattr(body, "video_ids", None)
        video_paths = getattr(body, "video_paths", None)
        try:
            return await asyncio.to_thread(
                execute_agent_index_sync,
                library_path,
                video_ids,
                video_paths,
            )
        except AgentIndexSyncRejected as exc:
            raise_api_error(exc.status_code, exc.code, exc.message)
        except Exception as exc:
            logger.exception("Agent index sync failed.")
            raise_api_error(500, "failed", str(exc))

    async def _add_subtitle_library(self, body: AgentAddLibraryRequest):
        from src.services.agent_index_sync import AgentIndexSyncRejected
        from src.services.agent_subtitle_sync import execute_agent_add_subtitle_library

        library_path = str(getattr(body, "library_path", "") or "").strip()
        try:
            return await asyncio.to_thread(execute_agent_add_subtitle_library, library_path)
        except AgentIndexSyncRejected as exc:
            raise_api_error(exc.status_code, exc.code, exc.message)
        except Exception as exc:
            logger.exception("Agent add subtitle library failed.")
            raise_api_error(500, "failed", str(exc))

    async def _include_subtitle_videos(self, body: AgentIncludeVideosRequest):
        from src.services.agent_index_sync import AgentIndexSyncRejected
        from src.services.agent_subtitle_sync import execute_agent_include_subtitle_videos

        video_paths = list(getattr(body, "video_paths", None) or [])
        try:
            return await asyncio.to_thread(execute_agent_include_subtitle_videos, video_paths)
        except AgentIndexSyncRejected as exc:
            raise_api_error(exc.status_code, exc.code, exc.message)
        except Exception as exc:
            logger.exception("Agent include subtitle videos failed.")
            raise_api_error(500, "failed", str(exc))

    async def _refresh_subtitle_libraries(self, body: Optional[AgentLibraryRefreshRequest] = None):
        from src.services.agent_index_sync import AgentIndexSyncRejected
        from src.services.agent_subtitle_sync import execute_agent_subtitle_refresh

        library_path = str(getattr(body, "library_path", "") or "").strip() or None
        try:
            return await asyncio.to_thread(execute_agent_subtitle_refresh, library_path)
        except AgentIndexSyncRejected as exc:
            raise_api_error(exc.status_code, exc.code, exc.message)
        except Exception as exc:
            logger.exception("Agent subtitle library refresh failed.")
            raise_api_error(500, "failed", str(exc))

    async def _subtitle_sync(self, body: Optional[AgentIndexSyncRequest] = None):
        from src.services.agent_index_sync import AgentIndexSyncRejected
        from src.services.agent_subtitle_sync import execute_agent_subtitle_sync

        library_path = str(getattr(body, "library_path", "") or "").strip() or None
        video_ids = getattr(body, "video_ids", None)
        video_paths = getattr(body, "video_paths", None)
        try:
            return await asyncio.to_thread(
                execute_agent_subtitle_sync,
                library_path,
                video_ids,
                video_paths,
            )
        except AgentIndexSyncRejected as exc:
            raise_api_error(exc.status_code, exc.code, exc.message)
        except Exception as exc:
            logger.exception("Agent subtitle sync failed.")
            raise_api_error(500, "failed", str(exc))

    async def _subtitle_libraries(self):
        try:
            return await asyncio.to_thread(list_agent_subtitle_libraries)
        except Exception as exc:
            logger.exception("Agent subtitle library list failed.")
            raise_api_error(500, "query_failed", str(exc))

    async def _subtitle_library_videos(
        self,
        library_path: Optional[str] = None,
        video_id: Optional[str] = None,
        q: Optional[str] = None,
        ready_only: bool = True,
        limit: int = 500,
        offset: int = 0,
    ):
        try:
            return await asyncio.to_thread(
                list_agent_subtitle_videos,
                library_path,
                video_id=video_id,
                q=q,
                ready_only=ready_only,
                limit=limit,
                offset=offset,
            )
        except KeyError as exc:
            raise_api_error(404, "invalid_request", str(exc))
        except Exception as exc:
            logger.exception("Agent subtitle video list failed.")
            raise_api_error(500, "query_failed", str(exc))

    async def _library_videos(
        self,
        library_path: Optional[str] = None,
        video_id: Optional[str] = None,
        q: Optional[str] = None,
        ready_only: bool = True,
        limit: int = 500,
        offset: int = 0,
    ):
        return await self._videos(
            library_path=library_path,
            video_id=video_id,
            q=q,
            ready_only=ready_only,
            limit=limit,
            offset=offset,
        )

    async def _videos(
        self,
        library_path: Optional[str] = None,
        video_id: Optional[str] = None,
        q: Optional[str] = None,
        ready_only: bool = True,
        limit: int = 500,
        offset: int = 0,
    ):
        try:
            payload = await asyncio.to_thread(
                list_agent_videos,
                library_path,
                video_id=video_id,
                q=q,
                ready_only=ready_only,
                limit=limit,
                offset=offset,
            )
        except KeyError as exc:
            raise_api_error(404, "invalid_request", str(exc))
        except ValueError as exc:
            raise_api_error(400, "invalid_request", str(exc))
        except Exception as exc:
            logger.exception("Agent synced videos list failed.")
            raise_api_error(500, "query_failed", str(exc))
        return JSONResponse(payload)

    async def _search_preset_detail(self, preset_id: str):
        try:
            return await asyncio.to_thread(get_agent_search_preset, preset_id)
        except KeyError as exc:
            raise_api_error(404, "invalid_request", str(exc))
        except ValueError as exc:
            raise_api_error(400, "invalid_request", str(exc))
        except Exception as exc:
            logger.exception("Agent preset detail failed.")
            raise_api_error(500, "query_failed", str(exc))

    async def _search_telemetry(self, locale: Optional[str] = None):
        try:
            return await asyncio.to_thread(get_agent_search_telemetry, locale=locale or "zh")
        except Exception as exc:
            logger.exception("Agent search telemetry failed.")
            raise_api_error(500, "query_failed", str(exc))

    async def _search(self, body: AgentSearchRequest):
        started = time.perf_counter()
        timeout_sec = _resolve_search_timeout_sec(body)
        try:
            payload = await asyncio.wait_for(
                asyncio.to_thread(execute_agent_search, body),
                timeout=timeout_sec,
            )
        except asyncio.TimeoutError:
            raise_api_error(
                503,
                "engine_busy",
                (
                    f"Search timed out after {int(timeout_sec)} seconds. "
                    "For precise image search, allow more time or reduce top_k / pixel rerank settings."
                ),
            )
        except SearchEngineBusyError as exc:
            raise_api_error(503, "engine_busy", str(exc))
        except IndexNotReadyError as exc:
            raise_api_error(409, "index_not_ready", str(exc))
        except _HTTP_EXCEPTION_TYPES:
            raise
        except ValueError as exc:
            raise_api_error(400, "invalid_request", str(exc))
        except RuntimeError as exc:
            logger.exception(
                "Agent search failed. video_id=%s",
                _agent_scope_video_ids(body),
            )
            raise_api_error(422, "query_failed", str(exc))
        except Exception as exc:
            logger.exception(
                "Agent search failed. video_id=%s",
                _agent_scope_video_ids(body),
            )
            raise_api_error(422, "query_failed", str(exc))

        payload.setdefault("meta", {})
        payload["meta"]["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        payload["meta"]["search_timeout_sec"] = int(timeout_sec)
        return JSONResponse(payload)

    async def _search_batch(self, body: AgentBatchSearchRequest):
        started = time.perf_counter()
        timeout_sec = _resolve_batch_search_export_timeout_sec(body)
        try:
            payload = await asyncio.wait_for(
                asyncio.to_thread(execute_agent_batch_search, body),
                timeout=timeout_sec,
            )
        except asyncio.TimeoutError:
            detail = (
                f"Batch search/export timed out after {int(timeout_sec)} seconds. "
                "Reduce batch size, use search_precision_mode=fast, or raise agent_api_batch_timeout_sec."
            )
            raise_api_error(503, "engine_busy", detail)
        except SearchEngineBusyError as exc:
            raise_api_error(503, "engine_busy", str(exc))
        except IndexNotReadyError as exc:
            raise_api_error(409, "index_not_ready", str(exc))
        except _HTTP_EXCEPTION_TYPES:
            raise
        except ValueError as exc:
            raise_api_error(400, "invalid_request", str(exc))
        except RuntimeError as exc:
            message = str(exc)
            if "ffmpeg" in message.lower() and "not available" in message.lower():
                raise_api_error(503, "engine_busy", message)
            raise_api_error(422, "export_failed", message)
        except Exception as exc:
            logger.exception("Agent batch search failed.")
            raise_api_error(422, "query_failed", str(exc))

        payload.setdefault("meta", {})
        payload["meta"]["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        payload["meta"]["batch_timeout_sec"] = int(timeout_sec)
        if body.export is not None:
            payload["meta"]["batch_export_enabled"] = True
        return JSONResponse(payload)

    async def _frames_extract(self, body: AgentFrameExtractRequest):
        from .frames import execute_agent_frame_extract

        started = time.perf_counter()
        try:
            payload = await asyncio.wait_for(
                asyncio.to_thread(execute_agent_frame_extract, body),
                timeout=15.0,
            )
        except asyncio.TimeoutError:
            raise_api_error(503, "engine_busy", "Frame extract timed out after 15 seconds.")
        except FileNotFoundError as exc:
            raise_api_error(404, "invalid_request", str(exc))
        except ValueError as exc:
            raise_api_error(400, "invalid_request", str(exc))
        except RuntimeError as exc:
            raise_api_error(422, "frame_extract_failed", str(exc))
        except Exception as exc:
            logger.exception("Agent frame extract failed.")
            raise_api_error(422, "frame_extract_failed", str(exc))

        payload.setdefault("meta", {})
        payload["meta"]["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        return JSONResponse(payload)

    async def _frames_extract_batch(self, body: AgentBatchFrameExtractRequest):
        from .frames import execute_agent_batch_frame_extract

        started = time.perf_counter()
        # Cap wall time: ~15s per frame budget, hard ceiling 120s.
        timeout_sec = min(120.0, max(30.0, 15.0 * max(1, len(body.items or []))))
        try:
            payload = await asyncio.wait_for(
                asyncio.to_thread(execute_agent_batch_frame_extract, body),
                timeout=timeout_sec,
            )
        except asyncio.TimeoutError:
            raise_api_error(
                503,
                "engine_busy",
                f"Batch frame extract timed out after {int(timeout_sec)} seconds.",
            )
        except ValueError as exc:
            raise_api_error(400, "invalid_request", str(exc))
        except Exception as exc:
            logger.exception("Agent batch frame extract failed.")
            raise_api_error(422, "frame_extract_failed", str(exc))

        payload.setdefault("meta", {})
        payload["meta"]["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        return JSONResponse(payload)

    async def _export_manifest(self, body: AgentManifestRequest):
        started = time.perf_counter()
        try:
            payload = await asyncio.wait_for(
                asyncio.to_thread(execute_export_manifest, body),
                timeout=30.0,
            )
        except ValueError as exc:
            raise_api_error(400, "invalid_request", str(exc))
        except Exception as exc:
            logger.exception("Agent manifest export failed.")
            raise_api_error(422, "query_failed", str(exc))

        payload.setdefault("meta", {})
        payload["meta"]["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        return JSONResponse(payload)

    async def _export_timeline(self, body: AgentTimelineExportRequest):
        from src.app.plugins import get_registry

        plugin_format = get_registry().export_formats.get(str(body.format or "").strip())
        if plugin_format is not None:
            # A plugin renders this format (minutes long): a timeout also stops the work.
            stop = threading.Event()
            return await self.run_local_work(
                plugin_format.work, timeout=plugin_format.timeout_sec, stop=stop, request=body, should_stop=stop.is_set
            )

        from .timeline_export import execute_agent_timeline_export

        started = time.perf_counter()
        try:
            payload = await asyncio.wait_for(
                asyncio.to_thread(execute_agent_timeline_export, body),
                timeout=180.0,
            )
        except asyncio.TimeoutError:
            raise_api_error(503, "engine_busy", "Timeline export timed out after 180 seconds.")
        except ValueError as exc:
            raise_api_error(400, "invalid_request", str(exc))
        except FileNotFoundError as exc:
            raise_api_error(404, "invalid_request", str(exc))
        except RuntimeError as exc:
            message = str(exc)
            lower = message.lower()
            if "pyjianyingdraft" in lower or "jianying" in lower:
                raise_api_error(422, "timeline_export_failed", message)
            raise_api_error(422, "timeline_export_failed", message)
        except Exception as exc:
            logger.exception("Agent timeline export failed.")
            raise_api_error(422, "timeline_export_failed", str(exc))

        payload.setdefault("meta", {})
        payload["meta"]["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        return JSONResponse(payload)

    async def _export_clip(self, body: AgentExportClipRequest):
        started = time.perf_counter()
        try:
            from .export_ops import resolve_export_clip_output_path

            output_path = resolve_export_clip_output_path(
                output_path=body.output_path,
                output_dir=body.output_dir,
                video_path=body.video_path,
                start_sec=body.start_sec,
                end_sec=body.end_sec,
                client_request_id=body.client_request_id,
            )
            payload = await asyncio.wait_for(
                asyncio.to_thread(
                    execute_export_clip,
                    video_path=body.video_path,
                    start_sec=body.start_sec,
                    end_sec=body.end_sec,
                    output_path=output_path,
                    client_request_id=body.client_request_id,
                    silent=body.silent,
                    encode_mode=body.encode_mode,
                ),
                timeout=120.0,
            )
        except asyncio.TimeoutError:
            raise_api_error(503, "engine_busy", "Clip export timed out after 120 seconds.")
        except FileNotFoundError as exc:
            raise_api_error(404, "invalid_request", str(exc))
        except ValueError as exc:
            raise_api_error(400, "invalid_request", str(exc))
        except RuntimeError as exc:
            message = str(exc)
            if "queue is busy" in message.lower():
                raise_api_error(503, "engine_busy", message)
            logger.exception(
                "Agent clip export failed. video_id=%s path=%s",
                _video_id_for_log(body.video_path),
                body.video_path,
            )
            raise_api_error(422, "export_failed", message)
        except Exception as exc:
            logger.exception(
                "Agent clip export failed. video_id=%s path=%s",
                _video_id_for_log(body.video_path),
                body.video_path,
            )
            raise_api_error(422, "export_failed", str(exc))

        payload.setdefault("meta", {})
        payload["meta"]["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        return JSONResponse(payload)

    async def _export_clips_batch(self, body: AgentBatchExportClipsRequest):
        from src.services.clip_export_service import resolve_batch_export_timeout_sec
        from src.utils import normalize_export_encode_mode

        started = time.perf_counter()
        default_mode = normalize_export_encode_mode(body.encode_mode or "copy")
        timeout_sec = resolve_batch_export_timeout_sec(len(body.items or []), default_mode)
        try:
            payload = await asyncio.wait_for(
                asyncio.to_thread(execute_batch_export_clips, body),
                timeout=timeout_sec,
            )
        except asyncio.TimeoutError:
            raise_api_error(
                503,
                "engine_busy",
                (
                    f"Batch clip export timed out after {int(timeout_sec)} seconds. "
                    "Reduce batch size or use encode_mode=copy."
                ),
            )
        except ValueError as exc:
            raise_api_error(400, "invalid_request", str(exc))
        except RuntimeError as exc:
            message = str(exc)
            if "ffmpeg" in message.lower() and "not available" in message.lower():
                raise_api_error(503, "engine_busy", message)
            raise_api_error(422, "export_failed", message)
        except Exception as exc:
            from src.services.search_scope import format_indexed_video_ids

            logger.exception(
                "Agent batch clip export failed. video_id=%s",
                format_indexed_video_ids(
                    str(getattr(item, "video_path", "") or "") for item in (body.items or [])
                ),
            )
            raise_api_error(422, "export_failed", str(exc))

        payload.setdefault("meta", {})
        payload["meta"]["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        payload["meta"]["batch_timeout_sec"] = int(timeout_sec)
        return JSONResponse(payload)
