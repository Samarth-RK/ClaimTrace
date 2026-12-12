"""WP7 — log scrubbing for URLs, raw IPs and noisy third-party loggers (DESIGN §16.1, §0 wp7.4)."""

import io
import json
import logging
from collections.abc import Callable

import pytest

from claimtrace_agent.config import Settings
from claimtrace_agent.logging_setup import (
    QUIET_LOGGERS,
    JsonFormatter,
    RedactionFilter,
    configure_logging,
    scrub_text,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "GET https://api.search.brave.com/res/v1/web/search?q=secret+claim",
            "GET https://api.search.brave.com/[redacted]",
        ),
        ("see http://user:pw@example.com:8080/a?b=c#d end", "see http://example.com:8080/[redacted] end"),
        ("host only https://example.com", "host only https://example.com"),
        ("host slash https://example.com/", "host slash https://example.com"),
        ('127.0.0.1:54321 - "POST /api/verify HTTP/1.1" 200', '[ip] - "POST /api/verify HTTP/1.1" 200'),
        ("client 203.0.113.9 connected", "client [ip] connected"),
        ("v6 [2001:db8::1]:443 here", "v6 [ip] here"),
        ("http://10.0.0.1/admin", "http://[ip]/[redacted]"),
        ("version 3.0.0 and 1.2.3 stay", "version 3.0.0 and 1.2.3 stay"),
        ("key=" + "b" * 40, "key=[redacted]"),
    ],
)
def test_wp7_scrub_text(raw: str, expected: str) -> None:
    assert scrub_text(raw) == expected


def test_wp7_filter_scrubs_urls_and_ips_in_message_args_and_extras() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactionFilter())
    log = logging.getLogger("claimtrace.test.wp7scrub")
    log.handlers = [handler]
    log.propagate = False
    log.setLevel(logging.INFO)
    log.info(
        "fetch %s from %s",
        "https://news.example.com/2024/secret-article-slug?utm=1",
        "198.51.100.7",
        extra={"target": "http://evil.example.com/x?q=private", "peers": ["192.0.2.1:80"]},
    )
    record = json.loads(stream.getvalue())
    blob = json.dumps(record)
    for leaked in ("secret-article-slug", "198.51.100.7", "q=private", "192.0.2.1"):
        assert leaked not in blob, leaked
    assert "news.example.com" in record["event"]  # hosts may be logged (§16.1)
    assert record["target"] == "http://evil.example.com/[redacted]"


def test_wp7_configure_logging_quiets_url_and_ip_loggers(settings_factory: Callable[..., Settings]) -> None:
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.NOTSET)
    configure_logging(settings_factory(log_level="DEBUG"))
    try:
        for name in ("httpx", "httpcore", "uvicorn.access"):
            assert name in QUIET_LOGGERS
            assert logging.getLogger(name).getEffectiveLevel() >= logging.WARNING, name
    finally:
        root = logging.getLogger()
        for h in [h for h in root.handlers if getattr(h, "_claimtrace", False)]:
            root.removeHandler(h)


def test_wp7_uvicorn_access_line_through_real_handler(settings_factory: Callable[..., Settings]) -> None:
    """Even if someone re-enables uvicorn.access, the handler scrubs the client IP."""
    configure_logging(settings_factory(log_level="INFO"))
    root = logging.getLogger()
    ours = next(h for h in root.handlers if getattr(h, "_claimtrace", False))
    stream = io.StringIO()
    ours.setStream(stream)  # type: ignore[attr-defined]
    access = logging.getLogger("uvicorn.access")
    access.setLevel(logging.INFO)
    try:
        access.info('%s - "%s %s HTTP/%s" %d', "203.0.113.50:61234", "POST", "/api/verify?x=1", "1.1", 200)
    finally:
        access.setLevel(logging.WARNING)
        root.removeHandler(ours)
    line = stream.getvalue()
    assert line, "access line should have been emitted"
    assert "203.0.113.50" not in line
    assert "[ip]" in line


# §0 wp8.5 — only real addresses are scrubbed; PIDs, ports and the server's own bind line pass
@pytest.mark.parametrize(
    "line",
    [
        "Started server process [12345]",
        "Waiting for application startup. pid=4242 port 8000",
        "Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)",
        "Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)",
        "Uvicorn running on http://[::]:8000 (Press CTRL+C to quit)",
        "Uvicorn running on http://[::1]:8000 (Press CTRL+C to quit)",
        "at 10:20:30, build 1.2.3 and [abc]",
        "listening on 0.0.0.0:8000",
        "bad quad 999.1.1.1 stays",
    ],
)
def test_wp8_scrub_leaves_non_client_addresses(line: str) -> None:
    assert scrub_text(line) == line


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("client 203.0.113.9.", "client [ip]."),
        ("peer 127.0.0.1:61000 closed", "peer [ip] closed"),  # loopback CLIENT, not a URL host
        ("peer [::1]:61000 closed", "peer [ip] closed"),
        ("from 2001:db8::5 now", "from [ip] now"),
        ("from 2001:db8::5. end", "from [ip]. end"),
        ("mapped ::ffff:192.0.2.1 x", "mapped [ip] x"),
        ("link fe80::1%eth0 x", "link [ip] x"),
        ("proxy http://192.168.1.10:8080/x", "proxy http://[ip]/[redacted]"),
        ("[2001:db8::7]:443 - GET", "[ip] - GET"),
    ],
)
def test_wp8_scrub_still_removes_client_addresses(raw: str, expected: str) -> None:
    assert scrub_text(raw) == expected
