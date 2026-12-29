"""Agent API error helpers."""

from __future__ import annotations

from typing import Any, Dict, Optional

from ._fastapi import HTTPException
from .constants import API_VERSION


class IndexNotReadyError(Exception):
    pass


class ApiRequestRejected(Exception):
    """Work refused a request: keeps its HTTP status, error code and extra details.

    Raised inside a plugin's blocking work (``AgentApiService.run_local_work``);
    the response body is this API's error envelope, so ``extra`` lands beside
    ``code`` and ``message``.
    """

    def __init__(self, status_code: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status_code = int(status_code)
        self.code = str(code)
        self.message = str(message)
        self.extra = dict(extra)


# Re-export for callers that import busy errors from errors.py
from .constants import SearchEngineBusyError  # noqa: E402

__all__ = [
    "ApiRequestRejected",
    "IndexNotReadyError",
    "SearchEngineBusyError",
    "api_error_payload",
    "raise_api_error",
]


def api_error_payload(code: str, message: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    error: Dict[str, Any] = {"code": str(code), "message": str(message)}
    if extra:
        error.update(extra)
    return {"api_version": API_VERSION, "ok": False, "error": error}


def raise_api_error(status_code: int, code: str, message: str, extra: Optional[Dict[str, Any]] = None) -> None:
    if HTTPException is None:
        raise RuntimeError(f"{code}: {message}")
    raise HTTPException(status_code=status_code, detail=api_error_payload(code, message, extra))
