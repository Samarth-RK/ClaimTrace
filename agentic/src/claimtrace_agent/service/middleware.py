"""ASGI middleware (DESIGN §14.1, §14.4): request id, origin check, last-resort error envelope.

Pure ASGI (not BaseHTTPMiddleware) so SSE responses stream untouched. The body limit is
enforced while reading the body (`read_limited_body`), so oversized chunked bodies are never
buffered whole.
"""

import logging
import re
import uuid
from collections.abc import Iterable

from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from claimtrace_agent.models.common import RequestErrorCode
from claimtrace_agent.service.errors import envelope_response
from claimtrace_agent.tracing import type_name

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "x-request-id"
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._\-]{8,64}$")


# DESIGN §14.1 — honour a well-formed client X-Request-ID, else a fresh uuid4 hex
def resolve_request_id(raw: str | None) -> str:
    if raw and _VALID_REQUEST_ID.match(raw):
        return raw
    return uuid.uuid4().hex


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", []):
        if key.lower() == name:
            return str(value.decode("latin-1"))
    return None


class RequestContextMiddleware:  # DESIGN §14.1 / §14.4
    """Assigns `request.state.request_id`, echoes `X-Request-ID`, and turns any unhandled
    exception into a 500 `internal_error` envelope (exception class logged, never the message)."""

    # DESIGN §14.1
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    # DESIGN §14.1
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = resolve_request_id(_header(scope, b"x-request-id"))
        scope.setdefault("state", {})["request_id"] = request_id
        started = False

        async def send_with_id(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"]
                headers.append((b"x-request-id", request_id.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception as exc:  # DESIGN §14.4 — never a bare traceback / default body
            logger.error(
                "unhandled_exception",
                extra={"request_id": request_id, "exc_type": type_name(exc)},
            )
            if started:
                return
            response = envelope_response(RequestErrorCode.INTERNAL_ERROR, request_id)
            await response(scope, receive, send_with_id)


class OriginCheckMiddleware:  # DESIGN §14.1 — 403 forbidden_origin for a present, not-allowed Origin
    # DESIGN §14.1
    def __init__(self, app: ASGIApp, *, allowed_origins: Iterable[str], path_prefix: str = "/api/") -> None:
        self.app = app
        self.allowed = frozenset(allowed_origins)
        self.path_prefix = path_prefix

    # DESIGN §14.1 — requests without Origin (curl, eval) are allowed
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and str(scope.get("path", "")).startswith(self.path_prefix):
            origin = _header(scope, b"origin")
            if origin is not None and origin not in self.allowed:
                request_id = scope.get("state", {}).get("request_id", "unknown")
                response = envelope_response(RequestErrorCode.FORBIDDEN_ORIGIN, request_id)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


class BodyTooLarge(Exception):  # DESIGN §14.4 — mapped to validation_error
    """Body exceeded MAX_BODY_BYTES."""


# DESIGN §14.1 / §14.4 — read at most max_bytes (Content-Length checked first)
async def read_limited_body(request: Request, max_bytes: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > max_bytes:
        raise BodyTooLarge
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > max_bytes:
            raise BodyTooLarge
        chunks.append(chunk)
    return b"".join(chunks)
