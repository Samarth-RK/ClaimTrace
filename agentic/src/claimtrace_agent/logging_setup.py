"""JSON logging with a privacy redaction filter (DESIGN §16.1, §4.1)."""

import hashlib
import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

from claimtrace_agent.config import Settings

REDACTED = "[redacted]"

# DESIGN §16.1 — record attributes that must never carry user/model content
REDACTED_ATTRIBUTES: frozenset[str] = frozenset(
    {"highlighted_text", "claim_text", "query", "content", "text", "prompt"}
)

# DESIGN §16.1 — secret patterns
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),
    re.compile(r"gsk_[A-Za-z0-9_\-]+"),
    re.compile(r"tvly-[A-Za-z0-9_\-]+"),
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
)
_KEY_VALUE_PATTERN = re.compile(r"((?:key|token)=)([A-Za-z0-9+/=_\-]{32,})", re.IGNORECASE)

# DESIGN §16.1, §0 wp7.4 — full URLs and raw IPs never reach a log line. A URL keeps its scheme
# and host (hosts may be logged); path, query and userinfo are dropped. IPv4 (with an optional
# port) and bracketed IPv6 literals become "[ip]".
_URL_PATTERN = re.compile(r"\b([a-z][a-z0-9+.\-]*)://([^\s/?#'\"<>]+)([^\s'\"<>]*)", re.IGNORECASE)
_IPV4_PATTERN = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?(?![\w.])")
_IPV6_BRACKET_PATTERN = re.compile(r"\[[0-9a-fA-F:.%]{2,}\](?::\d{1,5})?")
IP_PLACEHOLDER = "[ip]"

# DESIGN §16.1, §0 wp7.4 — third-party loggers whose INFO lines carry URLs or client IPs
QUIET_LOGGERS: tuple[str, ...] = ("httpx", "httpcore", "uvicorn.access", "hpack", "openai", "anthropic")

# Standard LogRecord attributes (anything else on a record came from `extra=`)
_STANDARD_ATTRS: frozenset[str] = frozenset(
    vars(logging.LogRecord("x", logging.INFO, "x", 0, "x", None, None)).keys()
) | {"message", "asctime", "taskName"}


# DESIGN §16.1 — mask secret patterns in a string
def mask_secrets(value: str) -> str:
    for pattern in _SECRET_PATTERNS:
        value = pattern.sub(REDACTED, value)
    return _KEY_VALUE_PATTERN.sub(lambda m: m.group(1) + REDACTED, value)


def _url_sub(match: re.Match[str]) -> str:
    host = match.group(2).rsplit("@", 1)[-1]  # drop userinfo
    host = _IPV4_PATTERN.sub(IP_PLACEHOLDER, _IPV6_BRACKET_PATTERN.sub(IP_PLACEHOLDER, host))
    rest = "/" + REDACTED if match.group(3) not in ("", "/") else ""
    return f"{match.group(1)}://{host}{rest}"


# DESIGN §16.1, §0 wp7.4 — secrets, then URLs (host kept), then raw IPs
def scrub_text(value: str) -> str:
    value = _URL_PATTERN.sub(_url_sub, mask_secrets(value))
    value = _IPV6_BRACKET_PATTERN.sub(IP_PLACEHOLDER, value)
    return _IPV4_PATTERN.sub(IP_PLACEHOLDER, value)


def _scrub(value: Any) -> Any:
    # DESIGN §16.1 — recursive masking of strings inside args/extras
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return {k: (REDACTED if k in REDACTED_ATTRIBUTES else _scrub(v)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(_scrub(v) for v in value)
    return value


class RedactionFilter(logging.Filter):  # DESIGN §16.1
    """Masks API-key patterns in messages/args/extras and replaces named attributes."""

    # DESIGN §16.1
    def filter(self, record: logging.LogRecord) -> bool:
        for attr in REDACTED_ATTRIBUTES:
            if attr in record.__dict__:
                setattr(record, attr, REDACTED)
        # render msg % args first so patterns split across template and args are still caught
        try:
            rendered = record.getMessage()
        except Exception:  # malformed format args: keep the template only
            rendered = str(record.msg)
        record.msg = scrub_text(rendered)
        record.args = None
        for key, value in list(record.__dict__.items()):
            if key not in _STANDARD_ATTRS and key not in REDACTED_ATTRIBUTES:
                record.__dict__[key] = _scrub(value)
        return True


class JsonFormatter(logging.Formatter):  # DESIGN §16.1 — one JSON object per line
    # DESIGN §16.1
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD_ATTRS:
                payload[key] = value
        if record.exc_info and record.exc_info[0] is not None:
            # DESIGN §16.1 — exception class names only, never messages
            payload["exc_type"] = record.exc_info[0].__name__
        return json.dumps(payload, default=str, ensure_ascii=False)


# DESIGN §4.1 / §16.1
def configure_logging(settings: Settings) -> None:
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_claimtrace", False):
            root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactionFilter())
    handler._claimtrace = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(settings.log_level.upper())
    # DESIGN §16.1, §0 wp7.4 — httpx/httpcore INFO lines carry full request URLs (Brave puts the
    # query in the URL); uvicorn access lines carry raw client IPs. Moved here from create_app so
    # every entry point (service, eval CLI, smoke script) gets it.
    for noisy in QUIET_LOGGERS:
        logging.getLogger(noisy).setLevel(logging.WARNING)


# DESIGN §4.1 — (sha256 hex, len)
def hash_text(text: str) -> tuple[str, int]:
    return hashlib.sha256(text.encode("utf-8")).hexdigest(), len(text)


# DESIGN §4.1 — sha256(salt + value)[:16]
def salted_hash(value: str, salt: str) -> str:
    return hashlib.sha256((salt + value).encode("utf-8")).hexdigest()[:16]
