from __future__ import annotations

import json
import logging
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Deque
from typing import Dict
from typing import Optional
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from app.config import settings
from app.errors import error_payload

logger = logging.getLogger("shs_agent.request")


class RequestContextMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[override]
        request_id = request.headers.get("x-request-id", str(uuid4()))
        start = time.perf_counter()
        request.state.request_id = request_id
        request.state.case_id = _extract_case_id(request.url.path)

        response = await call_next(request)
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers["x-request-id"] = request_id
        logger.info(
            json.dumps(
                {
                    "event": "http_request",
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "latency_ms": latency_ms,
                    "case_id": request.state.case_id,
                }
            )
        )
        return response


class ApiKeyMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[override]
        if _is_public_path(request.url.path):
            return await call_next(request)

        expected = settings.api_key
        provided = request.headers.get("x-api-key")
        if expected and provided != expected:
            return JSONResponse(
                status_code=401,
                content=error_payload(
                    "AUTH_INVALID_API_KEY",
                    "Unauthorized: missing or invalid API key",
                ),
            )

        if _requires_admin_key(request.url.path):
            admin_expected = settings.admin_api_key
            admin_provided = request.headers.get("x-admin-api-key")
            if admin_expected and admin_provided != admin_expected:
                return JSONResponse(
                    status_code=403,
                    content=error_payload(
                        "AUTH_INVALID_ADMIN_API_KEY",
                        "Forbidden: missing or invalid admin API key",
                    ),
                )
        return await call_next(request)


class MaxBodySizeMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[override]
        if request.method in {"POST", "PUT", "PATCH"}:
            length_header = request.headers.get("content-length")
            if length_header and int(length_header) > settings.max_body_bytes:
                return JSONResponse(
                    status_code=413,
                    content=error_payload(
                        "REQUEST_BODY_TOO_LARGE", "Request body too large"
                    ),
                )
        return await call_next(request)


class ToolRateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)
        self._lock = Lock()
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[override]
        path = request.url.path
        if request.method != "POST" or not (
            path.endswith("/vision-results") or path.endswith("/availability")
        ):
            return await call_next(request)

        now = time.time()
        window = settings.tool_rate_limit_window_seconds
        limit = settings.tool_rate_limit_max_requests
        key = f"{request.client.host if request.client else 'unknown'}:{path}"
        allowed = self._check_and_record(key=key, now=now, window=window, limit=limit)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content=error_payload(
                    "RATE_LIMIT_TOOL_ENDPOINT",
                    "Rate limit exceeded for tool endpoint",
                ),
            )
        return await call_next(request)

    def _check_and_record(self, key: str, now: float, window: int, limit: int) -> bool:
        with self._lock:
            entries = self._hits[key]
            threshold = now - window
            while entries and entries[0] < threshold:
                entries.popleft()
            if len(entries) >= limit:
                return False
            entries.append(now)
            return True


def _extract_case_id(path: str) -> Optional[str]:
    prefix = f"{settings.api_prefix}/cases/"
    if not path.startswith(prefix):
        return None
    remainder = path[len(prefix) :]
    case_id = remainder.split("/", 1)[0]
    return case_id or None


def _requires_admin_key(path: str) -> bool:
    admin_paths = (
        f"{settings.api_prefix}/jobs/process-next",
        f"{settings.api_prefix}/jobs/dead-letter",
        f"{settings.api_prefix}/metrics/queue",
    )
    if path in admin_paths:
        return True
    return path.startswith(f"{settings.api_prefix}/jobs/") and path.endswith("/retry")


def _is_public_path(path: str) -> bool:
    if path in {"/health", "/ready"}:
        return True
    return path.startswith(f"{settings.api_prefix}/voice/twilio/") or path.startswith(
        f"{settings.api_prefix}/voice/audio/"
    )
