"""API models (DESIGN §7.5)."""

from typing import Literal
from urllib.parse import urlsplit

from pydantic import ConfigDict, Field, field_validator

from claimtrace_agent.models.common import RequestErrorCode, StrictModel


class VerifyOptions(StrictModel):  # DESIGN §7.5
    max_claims: int = Field(default=6, ge=1, le=6)
    include_internal_trace: bool = False


class VerifyRequest(StrictModel):  # DESIGN §7.5
    model_config = ConfigDict(extra="ignore")
    highlighted_text: str = Field(min_length=20, max_length=2000)
    source_url: str = Field(max_length=2048)
    options: VerifyOptions | None = None

    # DESIGN §7.5 — absolute http(s) URL
    @field_validator("source_url")
    @classmethod
    def _absolute_http_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("source_url must be an absolute http(s) URL")
        # §0 AUDIT-SEC-M-1 — keep scheme://host[:port]/path only: query strings, fragments and
        # userinfo (tokens, session ids, search terms) never enter the pipeline or the cache.
        try:
            port = parts.port
        except ValueError as exc:
            raise ValueError("source_url has an invalid port") from exc
        netloc = parts.hostname + (f":{port}" if port is not None else "")
        if ":" in parts.hostname:  # IPv6 literal
            netloc = f"[{parts.hostname}]" + (f":{port}" if port is not None else "")
        return f"{parts.scheme}://{netloc}{parts.path or '/'}"


class ErrorEnvelope(StrictModel):  # DESIGN §7.5 / §14.4
    error: RequestErrorCode
    detail: str
    request_id: str
    retry_after_seconds: int | None = None


class HealthResponse(StrictModel):  # DESIGN §7.5 / §14.5
    status: Literal["ok"] = "ok"
    version: str
    schema_version: str = "agentic-1"


class ReadyChecks(StrictModel):  # DESIGN §7.5
    config: bool
    llm: bool
    search: bool


class ReadyResponse(StrictModel):  # DESIGN §7.5
    status: Literal["ready", "not_ready"]
    version: str
    checks: ReadyChecks
    reason: str | None = None
