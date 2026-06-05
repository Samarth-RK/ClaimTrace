# §12 Phase 0 — FastAPI application skeleton.
# /health, /ready, /metrics implemented fully; /api/verify is a 501 stub.
import os
import uuid
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.middleware.base import BaseHTTPMiddleware

load_dotenv()

from app.config import startup_validation  # noqa: E402
from app.logging_setup import configure_logging  # noqa: E402
from app.metrics import get_metrics  # noqa: E402
from app.models import VerifyRequest  # noqa: E402
from app.ratelimit import RateLimitMiddleware  # noqa: E402

_startup_config: dict | None = None
_startup_error: str | None = None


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


app.add_middleware(RequestIDMiddleware)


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
    """§6.1 — Stub (Phase 0). Full implementation in Phase 6."""
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    return JSONResponse(
        status_code=501,
        content={"error": "not_implemented", "request_id": request_id},
    )
