"""Exception hierarchy (DESIGN §10.6).

`ProviderError` lives in `providers/base.py`; `ToolValidationError` in `runtime/tool.py`.
"""

from typing import Literal

from claimtrace_agent.models.common import SearchBackendName

SearchErrorKind = Literal["rate_limited", "unavailable", "timeout", "auth", "bad_response"]


class ClaimTraceError(Exception):  # DESIGN §10.6
    """Base class for all ClaimTrace errors."""


class ConfigError(ClaimTraceError):  # DESIGN §10.6 / §15.3
    """Startup validation failed."""


class SearchError(ClaimTraceError):  # DESIGN §10.6 — one backend call failed
    # DESIGN §10.6
    def __init__(self, backend: SearchBackendName, kind: SearchErrorKind, message: str) -> None:
        super().__init__(f"{backend}:{kind}: {message}")
        self.backend = backend
        self.kind: SearchErrorKind = kind
        self.message = message


class AllBackendsFailed(ClaimTraceError):  # DESIGN §10.6 — every configured backend failed for one query
    # DESIGN §10.6
    def __init__(self, errors: list[SearchError]) -> None:
        kinds = ",".join(f"{e.backend}:{e.kind}" for e in errors) or "no backends configured"
        super().__init__(f"all search backends failed ({kinds})")
        self.errors: list[SearchError] = list(errors)


class SnapshotMiss(ClaimTraceError):  # DESIGN §10.6 / §13.3
    """Snapshot replay had no entry for the key."""


class FetchBlocked(ClaimTraceError):  # DESIGN §10.6 — SSRF / scheme / port / content-type policy
    """A fetch was refused by policy."""
