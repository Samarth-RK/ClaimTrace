"""App factory (DESIGN §14.8): `create_app(settings=None, *, deps=None, runner=None)`.

`app` is built lazily via module `__getattr__`, so importing this module (tests) never builds
default deps. WP3's seams are used exactly as DESIGN §10.1/§14.8 name them:
`orchestrator.deps.{Deps, build_default_deps, aclose_deps}` and
`orchestrator.pipeline.run_verification` (the default runner; tests inject a fake).
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

from claimtrace_agent import __version__
from claimtrace_agent.config import Settings, get_settings, raise_for_problems, startup_validation
from claimtrace_agent.config import settings_fingerprint as _settings_fingerprint
from claimtrace_agent.logging_setup import configure_logging
from claimtrace_agent.orchestrator.deps import Deps, aclose_deps, build_default_deps
from claimtrace_agent.orchestrator.pipeline import run_verification
from claimtrace_agent.prompts.versions import PROMPT_VERSION
from claimtrace_agent.service.cache import ResultCache
from claimtrace_agent.service.concurrency import RunGate
from claimtrace_agent.service.errors import install_error_handlers
from claimtrace_agent.service.metrics import ServiceMetrics
from claimtrace_agent.service.middleware import OriginCheckMiddleware, RequestContextMiddleware
from claimtrace_agent.service.ratelimit import RateLimiter, process_salt
from claimtrace_agent.service.routes import Runner, ServiceContext, router
from claimtrace_agent.tracing import type_name

logger = logging.getLogger("claimtrace_agent.service")

DEV_ORIGIN = "http://localhost:5173"
QUIET_LOGGERS = ("httpx", "httpcore", "uvicorn.access")


# DESIGN §14.6 — the fingerprint used in cache keys
def settings_fingerprint(settings: Settings) -> str:
    return _settings_fingerprint(settings, prompt_version=PROMPT_VERSION)


# DESIGN §14.8 — default runner = orchestrator.pipeline.run_verification
def default_runner() -> Runner:
    return run_verification


# DESIGN §14.1 — CORS origins
def allowed_origins(settings: Settings) -> list[str]:
    origins = [settings.allowed_extension_origin]
    if settings.env == "dev":
        origins.append(DEV_ORIGIN)
    return origins


class _DepsHolder:  # DESIGN §14.8 — injected deps, or default deps built once (lifespan or first use)
    def __init__(self, settings: Settings, deps: Deps | None) -> None:
        self.settings = settings
        self.deps = deps
        self.owned = False
        self._lock = asyncio.Lock()

    async def get(self) -> Deps:
        if self.deps is None:
            async with self._lock:
                if self.deps is None:
                    self.deps = build_default_deps(self.settings)
                    self.owned = True
        return self.deps

    async def close(self) -> None:
        if self.deps is not None and self.owned:
            try:
                await aclose_deps(self.deps)
            except Exception as exc:
                logger.warning("deps_close_failed", extra={"exc_type": type_name(exc)})
            self.deps = None
            self.owned = False


# DESIGN §14.8
def create_app(
    settings: Settings | None = None, *, deps: Deps | None = None, runner: Runner | None = None
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)
    # DESIGN §16.1 — httpx/httpcore INFO lines carry full request URLs (Brave puts queries in them)
    for noisy in QUIET_LOGGERS:
        logging.getLogger(noisy).setLevel(logging.WARNING)
    # DESIGN §15.3 — log problems; raise ConfigError in prod
    problems = startup_validation(settings)
    for problem in problems:
        logger.warning("config_problem", extra={"problem": problem})
    raise_for_problems(settings, problems)

    holder = _DepsHolder(settings, deps)
    metrics = ServiceMetrics()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # DESIGN §14.8 — default deps built in the lifespan, closed on shutdown
        if holder.deps is None:
            try:
                await holder.get()
            except Exception as exc:  # requests then fail with internal_error (retried lazily)
                logger.error("deps_build_failed", extra={"exc_type": type_name(exc)})
        try:
            yield
        finally:
            await holder.close()

    app = FastAPI(
        title="ClaimTrace Agentic",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if settings.env == "dev" else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.env == "dev" else None,
    )
    salt = settings.ip_hash_salt.get_secret_value() if settings.ip_hash_salt is not None else process_salt()
    app.state.ctx = ServiceContext(
        settings=settings,
        metrics=metrics,
        cache=ResultCache(
            max_entries=settings.cache_max_entries,
            ttl_s=settings.cache_ttl_s,
            ttl_historical_s=settings.cache_ttl_historical_s,
            negative_ttl_s=settings.cache_negative_ttl_s,
        ),
        limiter=RateLimiter(settings.rate_limit_per_hour),
        gate=RunGate(
            settings.max_concurrent_runs, settings.run_queue_timeout_s, on_change=metrics.set_in_flight
        ),
        fingerprint=settings_fingerprint(settings),
        ip_salt=salt,
        get_runner=(lambda: runner) if runner is not None else default_runner,
        get_deps=holder.get,
    )
    install_error_handlers(app)
    app.include_router(router)
    # Order: last added = outermost → RequestContext → OriginCheck → CORS → routes
    origins = allowed_origins(settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["POST", "GET", "OPTIONS"],
        allow_headers=["Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    app.add_middleware(OriginCheckMiddleware, allowed_origins=origins)
    app.add_middleware(RequestContextMiddleware)
    return app


_app: FastAPI | None = None


# DESIGN §14.8 — lazy module-level `app` (uvicorn `claimtrace_agent.service.app:app`)
def __getattr__(name: str) -> Any:
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
