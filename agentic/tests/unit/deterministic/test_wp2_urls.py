"""WP2 — URL helpers (DESIGN §12.8; UT-URL-01..02)."""

import pytest

from claimtrace_agent.deterministic.urls import (
    canonicalize_url,
    check_url_allowed,
    is_http_url,
    is_public_ip,
    literal_ip_host,
    strip_tracking_params,
)
from claimtrace_agent.errors import FetchBlocked

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "HTTPS://WWW.Example.COM/Path/?utm_source=x&utm_campaign=y&id=7#section",
            "https://www.example.com/Path?id=7",
        ),
        ("https://example.com/a?fbclid=1&gclid=2&ref=3&mc_cid=4&mc_eid=5", "https://example.com/a"),
        ("http://example.com:80/a/", "http://example.com/a"),
        ("https://example.com:443/", "https://example.com/"),
        ("https://example.com:8443/a", "https://example.com:8443/a"),
        ("https://example.com", "https://example.com/"),
        ("https://example.com/", "https://example.com/"),
        ("https://example.com/a?b=1&a=2", "https://example.com/a?b=1&a=2"),
        ("https://example.com/a?reference=1", "https://example.com/a?reference=1"),
    ],
)
def test_ut_url_01_canonicalize(raw: str, expected: str) -> None:
    assert canonicalize_url(raw) == expected


def test_ut_url_01_strip_tracking_and_http() -> None:
    assert strip_tracking_params("https://a.example/x?utm_medium=e&q=1") == "https://a.example/x?q=1"
    assert strip_tracking_params("https://a.example/x") == "https://a.example/x"
    assert is_http_url("https://a.example/x") and is_http_url("http://a.example")
    assert not is_http_url("ftp://a.example/x")
    assert not is_http_url("javascript:alert(1)")
    assert not is_http_url("https:///nohost")


@pytest.mark.parametrize(
    ("ip", "public"),
    [
        ("8.8.8.8", True),
        ("93.184.216.34", True),
        ("2606:4700:4700::1111", True),
        ("::ffff:8.8.8.8", True),
        ("127.0.0.1", False),
        ("10.0.0.5", False),
        ("172.16.3.4", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("100.127.255.254", False),
        ("0.0.0.0", False),  # noqa: S104
        ("224.0.0.1", False),
        ("240.0.0.1", False),
        ("::1", False),
        ("fc00::1", False),
        ("fd12:3456::1", False),
        ("fe80::1", False),
        ("::ffff:127.0.0.1", False),
        ("::ffff:169.254.169.254", False),
        ("not-an-ip", False),
    ],
)
def test_ut_url_02_is_public_ip(ip: str, public: bool) -> None:
    assert is_public_ip(ip) is public


@pytest.mark.parametrize(
    ("url", "ips"),
    [
        ("http://localhost/", ["127.0.0.1"]),
        ("http://intranet.example/", ["10.1.2.3"]),
        ("http://metadata.example/latest", ["169.254.169.254"]),
        ("http://v6.example/", ["::1"]),
        ("http://ula.example/", ["fc00::7"]),
        ("http://cgnat.example/", ["100.64.1.1"]),
        ("http://mapped.example/", ["::ffff:10.0.0.1"]),
        ("http://mixed.example/", ["8.8.8.8", "10.0.0.1"]),
        ("http://example.com:8080/", ["93.184.216.34"]),
        ("file:///etc/passwd", ["93.184.216.34"]),
        ("gopher://example.com/", ["93.184.216.34"]),
        ("http://user:pass@example.com/", ["93.184.216.34"]),
        ("http://user@example.com/", ["93.184.216.34"]),
        ("http://example.com/", []),
    ],
)
def test_ut_url_02_check_url_allowed_blocks(url: str, ips: list[str]) -> None:
    with pytest.raises(FetchBlocked):
        check_url_allowed(url, ips)


def test_ut_url_02_check_url_allowed_passes() -> None:
    check_url_allowed("https://example.com/a", ["93.184.216.34"])
    check_url_allowed("http://example.com:80/a", ["93.184.216.34", "2606:2800:220:1::1"])
    check_url_allowed("https://example.com:443/a", ["93.184.216.34"])


def test_literal_ip_host() -> None:
    assert literal_ip_host("http://127.0.0.1:80/x") == "127.0.0.1"
    assert literal_ip_host("http://[::1]/x") == "::1"
    assert literal_ip_host("https://example.com/") is None
