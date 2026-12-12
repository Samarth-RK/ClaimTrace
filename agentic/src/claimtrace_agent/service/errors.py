"""Error envelope (DESIGN §14.4): RequestErrorCode → (status, fixed detail) map + handlers.

v1 reference: C:\\Claude\\ClaimTrace\\app\\main.py (`_ERROR_MAP`, §6.1 envelope).
"""

import logging
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from claimtrace_agent.models.api import ErrorEnvelope
from claimtrace_agent.models.common import RequestErrorCode
from claimtrace_agent.models.domain import RequestFailure

logger = logging.getLogger(__name__)

VALIDATION_PREFIX = "Request body is invalid: "
_MAX_SUMMARY = 200


@dataclass(frozen=True)
class ErrorSpec:  # DESIGN §14.4
    status: int
    detail: str
    retry_after_seconds: int | None = None


# DESIGN §14.4 — the status map (detail texts are fixed; never echo user text)
ERROR_MAP: dict[RequestErrorCode, ErrorSpec] = {
    RequestErrorCode.VALIDATION_ERROR: ErrorSpec(422, VALIDATION_PREFIX.rstrip(": ")),
    RequestErrorCode.LANGUAGE_NOT_SUPPORTED: ErrorSpec(422, "Only English text is supported."),
    RequestErrorCode.NO_CLAIMS: ErrorSpec(
        422, "No checkable factual claims were found in the selected text."
    ),
    RequestErrorCode.FORBIDDEN_ORIGIN: ErrorSpec(403, "Origin not allowed."),
    RequestErrorCode.RATE_LIMIT_EXCEEDED: ErrorSpec(429, "Rate limit exceeded. Try again later."),
    RequestErrorCode.LLM_UNAVAILABLE: ErrorSpec(
        503, "The language model is temporarily unavailable.", retry_after_seconds=30
    ),
    RequestErrorCode.SERVICE_BUSY: ErrorSpec(
        503, "Server is busy. Try again shortly.", retry_after_seconds=10
    ),
    RequestErrorCode.NOT_READY: ErrorSpec(503, "Service not ready.", retry_after_seconds=10),
    RequestErrorCode.INTERNAL_ERROR: ErrorSpec(500, "Unexpected server error."),
    # DESIGN §0 wp7.1 — routing and /metrics auth codes (were validation_error / forbidden_origin)
    RequestErrorCode.NOT_FOUND: ErrorSpec(404, "Not found."),
    RequestErrorCode.UNAUTHORIZED: ErrorSpec(401, "Not authorized."),
}

# DESIGN §14.4, §0 wp7.1 — routing errors map to not_found (status kept: 404 or 405)
_NOT_FOUND_DETAILS: dict[int, str] = {
    404: "Not found: no such route.",
    405: "Not found: method not allowed on this route.",
}


# DESIGN §14.4 — envelope model for a code (detail fixed by the map unless given)
def build_envelope(
    code: RequestErrorCode,
    request_id: str,
    *,
    detail: str | None = None,
    retry_after_seconds: int | None = None,
) -> ErrorEnvelope:
    spec = ERROR_MAP[code]
    return ErrorEnvelope(
        error=code,
        detail=detail if detail is not None else spec.detail,
        request_id=request_id,
        retry_after_seconds=retry_after_seconds
        if retry_after_seconds is not None
        else spec.retry_after_seconds,
    )


# DESIGN §14.4 — JSON response for an envelope (Retry-After header mirrors the field)
def envelope_response(
    code: RequestErrorCode,
    request_id: str,
    *,
    detail: str | None = None,
    retry_after_seconds: int | None = None,
    status: int | None = None,
) -> JSONResponse:
    envelope = build_envelope(code, request_id, detail=detail, retry_after_seconds=retry_after_seconds)
    headers: dict[str, str] = {}
    if envelope.retry_after_seconds is not None:
        headers["Retry-After"] = str(envelope.retry_after_seconds)
    return JSONResponse(
        status_code=status if status is not None else ERROR_MAP[code].status,
        content=envelope.model_dump(mode="json"),
        headers=headers,
    )


# DESIGN §14.4 — a pipeline RequestFailure → fixed-text envelope (runner detail is not echoed)
def failure_envelope(failure: RequestFailure, request_id: str) -> ErrorEnvelope:
    return build_envelope(failure.code, request_id)


# DESIGN §14.4 — validation_error detail: pydantic summary ≤200 chars, locations + error types only
def validation_detail(errors: list[str]) -> str:
    summary = "; ".join(errors) if errors else "invalid"
    return (VALIDATION_PREFIX + summary)[: len(VALIDATION_PREFIX) + _MAX_SUMMARY]


# DESIGN §14.4 — never include `input`/`msg` (they can echo user text)
def summarize_validation_error(exc: ValidationError | RequestValidationError) -> str:
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err.get("loc", ()) if p != "body") or "body"
        parts.append(f"{loc}: {err.get('type', 'invalid')}")
    return validation_detail(parts)


def request_id_of(request: Request) -> str:
    # DESIGN §14.1 — set by RequestContextMiddleware
    return str(getattr(request.state, "request_id", "unknown"))


# DESIGN §14.4 — FastAPI's RequestValidationError → validation_error envelope (CT-04)
async def _on_request_validation(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101 — handler registered for this type only
    return envelope_response(
        RequestErrorCode.VALIDATION_ERROR,
        request_id_of(request),
        detail=summarize_validation_error(exc),
    )


# DESIGN §14.4 — Starlette HTTP errors (404/405/…) never use the default {"detail": …} body (CT-04)
async def _on_http_exception(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    status = exc.status_code
    if status >= 500:
        return envelope_response(RequestErrorCode.INTERNAL_ERROR, request_id_of(request), status=status)
    if status in _NOT_FOUND_DETAILS:
        return envelope_response(
            RequestErrorCode.NOT_FOUND,
            request_id_of(request),
            detail=_NOT_FOUND_DETAILS[status],
            status=status,
        )
    if status == 401:
        return envelope_response(RequestErrorCode.UNAUTHORIZED, request_id_of(request))
    return envelope_response(
        RequestErrorCode.VALIDATION_ERROR,
        request_id_of(request),
        detail="Request is invalid.",
        status=status,
    )


# DESIGN §14.4 — register the handlers on an app
def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _on_request_validation)
    app.add_exception_handler(StarletteHTTPException, _on_http_exception)
