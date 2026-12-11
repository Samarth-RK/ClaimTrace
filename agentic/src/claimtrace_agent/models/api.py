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
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("source_url must be an absolute http(s) URL")
        return value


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
