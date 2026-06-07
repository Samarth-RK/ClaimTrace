# §12 Phase 6 — FastAPI application. /api/verify fully wired.
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.middleware.base import BaseHTTPMiddleware

load_dotenv()

from app.cache import get_cache  # noqa: E402
from app.config import startup_validation  # noqa: E402
from app.logging_setup import configure_logging  # noqa: E402
from app.metrics import (  # noqa: E402
    cache_hits_total,
    cache_misses_total,
    get_metrics,
    request_duration_seconds,
    requests_total,
    verdict_total,
)
from app.models import VerifyRequest  # noqa: E402
from app.orchestrator import run_pipeline  # noqa: E402
from app.ratelimit import RateLimitMiddleware  # noqa: E402
from app.utils.llm_provider import get_llm_provider  # noqa: E402

logger = logging.getLogger(__name__)

_startup_config: dict | None = None
_startup_error: str | None = None

_ALLOWED_ORIGIN_ENV = "ALLOWED_EXTENSION_ORIGIN"


# ---------------------------------------------------------------------------
# Lifespan: startup validation + structured logging init
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _startup_config, _startup_error
    log_level = os.getenv("LOG_LEVEL", "INFO")
    configure_logging(log_level)
    try:
        _startup_config = startup_validation()
    except ValueError as exc:
        _startup_error = str(exc)
    yield
    # Graceful shutdown — in-flight requests drain before process exit (NFR-8b)


# ---------------------------------------------------------------------------
# App instance
# ---------------------------------------------------------------------------

app = FastAPI(title="ClaimTrace", version="3.0.0", lifespan=lifespan)

# CORS: allow only the pinned extension origin (NFR-15)
_allowed_origin = os.getenv("ALLOWED_EXTENSION_ORIGIN", "")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[_allowed_origin] if _allowed_origin else [],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Idempotency-Key"],
)

# Rate limiting for /api/verify (NFR-10)
_rate_limit = int(os.getenv("RATE_LIMIT_PER_HOUR", "20"))
app.add_middleware(RateLimitMiddleware, rate_per_hour=_rate_limit)


# ---------------------------------------------------------------------------
# Request-ID middleware: injects UUID into request state + X-Request-ID header
# ---------------------------------------------------------------------------


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


class OriginCheckMiddleware(BaseHTTPMiddleware):
    """Reject /api/ requests from non-extension origins (NFR-15).
    Reads ALLOWED_EXTENSION_ORIGIN dynamically so tests can override it."""

    async def dispatch(self, request: Request, call_next):
        if request.url.path.startswith("/api/"):
            allowed = os.getenv(_ALLOWED_ORIGIN_ENV, "")
            if allowed:
                origin = request.headers.get("origin", "")
                if origin != allowed:
                    return JSONResponse(
                        status_code=403,
                        content={"error": "forbidden_origin"},
                    )
        return await call_next(request)


app.add_middleware(RequestIDMiddleware)
app.add_middleware(OriginCheckMiddleware)


# ---------------------------------------------------------------------------
# Exception handlers — emit the §6.1 error envelope ({"error", "detail",
# "request_id"}) instead of FastAPI's default {"detail": ...} so the extension
# can key on body.error (api.ts). See PHASE8.md F-1.
# ---------------------------------------------------------------------------


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """§6.1 — request body validation failures return a 422 with `error`."""
    request_id = getattr(request.state, "request_id", "unknown")
    errors = exc.errors()
    if errors:
        first = errors[0]
        loc = ".".join(str(p) for p in first.get("loc", ()) if p != "body")
        msg = first.get("msg", "Invalid request")
        detail = f"{loc}: {msg}" if loc else msg
    else:
        detail = "Invalid request"
    return JSONResponse(
        status_code=422,
        content={
            "error": "validation_error",
            "detail": detail,
            "request_id": request_id,
        },
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/health")
async def health():
    """§6.2 — Liveness probe. Always 200 when process is up (NFR-23)."""
    return {"status": "ok", "version": "3.0.0"}


@app.get("/ready")
async def ready():
    """§6.3 — Readiness probe. 503 if startup validation failed (NFR-23, AC-22)."""
    if _startup_error:
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "reason": _startup_error},
        )
    return {"status": "ready", "version": "3.0.0"}


@app.get("/metrics")
async def metrics():
    """§6.4 — Prometheus text exposition (NFR-22). Not CORS-exposed to extension."""
    return PlainTextResponse(
        content=get_metrics(), media_type="text/plain; version=0.0.4"
    )


@app.post("/api/verify")
async def verify(request: Request, body: VerifyRequest):
    """§6.1 — Full verification pipeline with LRU cache and rate limiting."""
    # §14.2 — observability: time the request and count outcomes/verdicts.
    start = time.monotonic()
    cache = get_cache()
    cache_key = cache.make_key(body.highlighted_text, body.source_url)

    cached = await cache.get(cache_key)
    if cached:
        logger.info(
            "Cache hit request_id=%s",
            getattr(request.state, "request_id", "unknown"),
        )
        cache_hits_total.inc()
        requests_total.labels(status="200").inc()
        request_duration_seconds.observe(time.monotonic() - start)
        # §6.1 — a cache hit returns the stored result with cache_hit=true
        return cached.model_copy(update={"cache_hit": True})

    cache_misses_total.inc()
    provider = get_llm_provider()
    result = await run_pipeline(
        highlighted_text=body.highlighted_text,
        source_url=body.source_url,
        provider=provider,
    )

    if isinstance(result, dict) and "error" in result:
        # §6.1 — sentinel bodies carry the machine-readable `error` code the
        # extension keys on (api.ts reads body.error). NOT FastAPI's default
        # {"detail": ...}. Each sentinel maps to a (status, detail) pair:
        #   - language_not_supported / no_claims → 422 (non-retriable client cases)
        #   - llm_unavailable → 503 (transient upstream outage, retriable; NFR-8a)
        request_id = getattr(request.state, "request_id", "unknown")
        _ERROR_MAP: dict[str, tuple[int, str]] = {
            "language_not_supported": (
                422,
                "ClaimTrace currently supports English text only.",
            ),
            "no_claims": (
                422,
                "No verifiable factual claims found in the selected text.",
            ),
            "llm_unavailable": (
                503,
                "The analysis service is temporarily unavailable. Please try again.",
            ),
        }
        status_code, detail = _ERROR_MAP.get(
            result["error"], (422, "Request could not be processed.")
        )
        requests_total.labels(status=str(status_code)).inc()
        request_duration_seconds.observe(time.monotonic() - start)
        return JSONResponse(
            status_code=status_code,
            content={
                "error": result["error"],
                "detail": detail,
                "request_id": request_id,
            },
        )

    # At this point result is always VerificationResult (dict cases raised above)
    from app.models import VerificationResult  # noqa: PLC0415

    assert isinstance(result, VerificationResult)
    await cache.set(cache_key, result)
    requests_total.labels(status="200").inc()
    for verdict in result.verdicts:
        verdict_total.labels(verdict=verdict.verdict.value).inc()
    request_duration_seconds.observe(time.monotonic() - start)
    return result
