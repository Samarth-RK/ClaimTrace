"""SearchService (DESIGN §11.1): ordered backend fallback chain + snapshot record/replay (§13.3)."""

import contextlib
from collections.abc import Callable, Sequence
from typing import Literal

import httpx

from claimtrace_agent.config import Settings
from claimtrace_agent.errors import AllBackendsFailed, SearchError
from claimtrace_agent.models.common import SearchBackendName
from claimtrace_agent.models.domain import SearchHit
from claimtrace_agent.search.base import SearchBackend
from claimtrace_agent.search.brave import BraveBackend
from claimtrace_agent.search.serper import SerperBackend
from claimtrace_agent.search.snapshot import SnapshotStore
from claimtrace_agent.search.tavily import TavilyBackend

SnapshotMode = Literal["off", "record", "replay", "replay_or_live"]


class SearchService:  # DESIGN §11.1
    # DESIGN §11.1 — `trace_counter` receives "<backend>:<outcome>" (ok | error kind) for metrics.
    def __init__(
        self,
        backends: Sequence[SearchBackend],
        *,
        snapshot: SnapshotStore | None,
        mode: SnapshotMode,
        trace_counter: Callable[[str], None] | None = None,
    ) -> None:
        if mode != "off" and snapshot is None:
            raise ValueError(f"snapshot mode {mode!r} needs a SnapshotStore")
        self.backends: list[SearchBackend] = list(backends)
        self.snapshot = snapshot
        self.mode: SnapshotMode = mode
        self._count = trace_counter

    # DESIGN §11.1 — name of the first backend in the chain (fallback detection), None if empty.
    @property
    def primary_backend(self) -> SearchBackendName | None:
        return self.backends[0].name if self.backends else None

    def _counter(self, label: str) -> None:
        if self._count is not None:
            with contextlib.suppress(Exception):  # metrics must never break search
                self._count(label)

    # DESIGN §11.1 — returns (hits, backend_used, snapshot_hit). Tries each backend in order
    # until one succeeds (an empty list is a success). Raises AllBackendsFailed if all raise.
    # Snapshot (§13.3): replay never calls live (a miss → ([], SNAPSHOT, False));
    # replay_or_live falls back to live on a miss and records; record calls live and writes.
    async def search(
        self, query: str, *, max_results: int
    ) -> tuple[list[SearchHit], SearchBackendName, bool]:
        key = self.snapshot.search_key(query, max_results) if self.snapshot is not None else None
        if self.snapshot is not None and key is not None and self.mode in ("replay", "replay_or_live"):
            stored = self.snapshot.get(key)
            if stored is not None:
                hits = [SearchHit.model_validate(h) for h in stored.get("hits", [])]
                return hits, SearchBackendName.SNAPSHOT, True
            if self.mode == "replay":
                return [], SearchBackendName.SNAPSHOT, False
        hits, backend = await self._live(query, max_results)
        if self.snapshot is not None and key is not None and self.mode in ("record", "replay_or_live"):
            self.snapshot.put(
                key,
                {
                    "query": query,
                    "max_results": max_results,
                    "backend": backend.value,
                    "hits": [h.model_dump(mode="json") for h in hits],
                },
            )
        return hits, backend, False

    async def _live(self, query: str, max_results: int) -> tuple[list[SearchHit], SearchBackendName]:
        # DESIGN §11.1 / F5 — next backend on any failure; unexpected exceptions count as unavailable.
        errors: list[SearchError] = []
        for backend in self.backends:
            try:
                hits = await backend.search(query, max_results=max_results)
            except SearchError as exc:
                errors.append(exc)
                self._counter(f"{backend.name.value}:{exc.kind}")
                continue
            except Exception as exc:
                errors.append(SearchError(backend.name, "unavailable", type(exc).__name__))
                self._counter(f"{backend.name.value}:unavailable")
                continue
            self._counter(f"{backend.name.value}:ok")
            return hits, backend.name
        raise AllBackendsFailed(errors)

    # DESIGN §11.1 — the HTTP client is owned by the caller (Deps); nothing to release here.
    async def aclose(self) -> None:
        return None


# DESIGN §4.1 — backends in SEARCH_BACKENDS order, skipping those without API keys; snapshot
# store at SNAPSHOT_DIR/SNAPSHOT_SET unless SNAPSHOT_MODE=off.
def build_search_service(settings: Settings, http: httpx.AsyncClient) -> SearchService:
    backends: list[SearchBackend] = []
    for name in settings.search_backend_list:
        if name == "serper" and settings.serper_api_key is not None:
            backends.append(
                SerperBackend(settings.serper_api_key.get_secret_value(), http, settings.search_timeout_s)
            )
        elif name == "tavily" and settings.tavily_api_key is not None:
            backends.append(
                TavilyBackend(settings.tavily_api_key.get_secret_value(), http, settings.search_timeout_s)
            )
        elif name == "brave" and settings.brave_api_key is not None:
            backends.append(
                BraveBackend(settings.brave_api_key.get_secret_value(), http, settings.search_timeout_s)
            )
    snapshot = None
    if settings.snapshot_mode != "off":
        snapshot = SnapshotStore(settings.snapshot_dir / settings.snapshot_set)
    return SearchService(backends, snapshot=snapshot, mode=settings.snapshot_mode)
