"""WP7 — DNS-pinned page fetches (DESIGN §11.4, §0 wp7.3; closes amendment WP2-8).

These tests run real httpx + httpcore request handling over a fake network backend, so the
pinning is exercised exactly where production connects, with no sockets.
"""

import ssl
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import httpcore
import httpx
import pytest

from claimtrace_agent.config import Settings
from claimtrace_agent.models.common import FetchStatus
from claimtrace_agent.search.fetch import (
    PageFetcher,
    PinnedNetworkBackend,
    PinnedTransport,
    build_page_fetcher,
    build_pinned_client,
)

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "search"
ARTICLE = (FIXTURES / "article.html").read_text(encoding="utf-8")
CLAIM = "Country Z unemployment fell to 4.1 percent in March"
PUBLIC_A = "93.184.216.34"
PUBLIC_B = "93.184.216.35"


def http_response(status: int = 200, body: str = ARTICLE, headers: dict[str, str] | None = None) -> bytes:
    raw = body.encode("utf-8")
    hdrs = {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(raw))}
    hdrs.update(headers or {})
    head = f"HTTP/1.1 {status} X\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n"
    return head.encode("ascii") + raw


class FakeStream(httpcore.AsyncNetworkStream):
    def __init__(self, backend: "FakeBackend", response: bytes) -> None:
        self.backend = backend
        self._chunks = [response]
        self.written = b""

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:  # noqa: ASYNC109 — httpcore interface signature
        return self._chunks.pop(0) if self._chunks else b""

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:  # noqa: ASYNC109 — httpcore interface signature
        self.written += buffer
        self.backend.requests.append(buffer)

    async def aclose(self) -> None:
        return None

    async def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,  # noqa: ASYNC109 — httpcore interface signature
    ) -> httpcore.AsyncNetworkStream:
        self.backend.sni.append(server_hostname)
        return self

    def get_extra_info(self, info: str) -> Any:
        return None


class FakeBackend(httpcore.AsyncNetworkBackend):
    """Records where httpcore connects; serves one canned response per connection."""

    def __init__(self, responses: dict[str, bytes]) -> None:
        self.responses = responses  # keyed by the IP connected to
        self.connects: list[tuple[str, int]] = []
        self.sni: list[str | None] = []
        self.requests: list[bytes] = []

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 — httpcore interface signature
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        self.connects.append((host, port))
        return FakeStream(self, self.responses.get(host, http_response(502, "no route")))

    async def sleep(self, seconds: float) -> None:
        return None


class SequenceResolver:
    """Returns successive answers per host: the rebinding attacker's DNS."""

    def __init__(self, answers: dict[str, list[list[str]]]) -> None:
        self.answers = {h: list(a) for h, a in answers.items()}
        self.calls: list[str] = []

    async def __call__(self, host: str) -> list[str]:
        self.calls.append(host)
        seq = self.answers.get(host)
        if not seq:
            raise OSError("no such host")
        return seq.pop(0) if len(seq) > 1 else seq[0]


def make_fetcher(
    settings: Settings, backend: FakeBackend, resolver: Callable[[str], Any]
) -> tuple[PageFetcher, httpx.AsyncClient]:
    client = build_pinned_client(settings, inner=backend)
    return PageFetcher(client, settings, snapshot=None, mode="off", resolver=resolver), client


async def test_wp7_fetch_connects_to_validated_ip_with_hostname_host_header(
    settings_factory: Callable[..., Settings],
) -> None:
    backend = FakeBackend({PUBLIC_A: http_response()})
    fetcher, client = make_fetcher(
        settings_factory(), backend, SequenceResolver({"news.example.com": [[PUBLIC_A]]})
    )
    async with client:
        status, window = await fetcher.fetch_window("http://news.example.com/jobs", CLAIM)
    assert status == FetchStatus.OK and window is not None
    assert backend.connects == [(PUBLIC_A, 80)]
    assert b"\r\nHost: news.example.com\r\n" in backend.requests[0]


async def test_wp7_https_keeps_sni_and_cert_hostname(settings_factory: Callable[..., Settings]) -> None:
    backend = FakeBackend({PUBLIC_A: http_response()})
    fetcher, client = make_fetcher(
        settings_factory(), backend, SequenceResolver({"news.example.com": [[PUBLIC_A]]})
    )
    async with client:
        status, _ = await fetcher.fetch_window("https://news.example.com/jobs", CLAIM)
    assert status == FetchStatus.OK
    assert backend.connects == [(PUBLIC_A, 443)]
    assert backend.sni == ["news.example.com"]  # SNI + certificate check use the hostname


async def test_wp7_dns_rebinding_attempt_is_blocked(settings_factory: Callable[..., Settings]) -> None:
    # The attacker's DNS answers public first (passes the check), then 127.0.0.1. Without
    # pinning, httpx's own resolution would get the second answer and reach loopback.
    resolver = SequenceResolver({"rebind.example.com": [[PUBLIC_A], ["127.0.0.1"], ["127.0.0.1"]]})
    backend = FakeBackend({PUBLIC_A: http_response()})
    fetcher, client = make_fetcher(settings_factory(), backend, resolver)
    async with client:
        status, _ = await fetcher.fetch_window("http://rebind.example.com/", CLAIM)
    assert status == FetchStatus.OK
    assert resolver.calls == ["rebind.example.com"]  # resolved once; the connection never re-resolves
    assert [ip for ip, _ in backend.connects] == [PUBLIC_A]
    # second fetch: DNS now says loopback → blocked before any connection
    async with build_pinned_client(settings_factory(), inner=backend) as client2:
        fetcher2 = PageFetcher(client2, settings_factory(), snapshot=None, mode="off", resolver=resolver)
        assert await fetcher2.fetch_window("http://rebind.example.com/", CLAIM) == (FetchStatus.BLOCKED, None)
    assert [ip for ip, _ in backend.connects] == [PUBLIC_A]


@pytest.mark.parametrize(
    "ip",
    [
        "10.0.0.7",  # private
        "192.168.1.1",  # private
        "172.16.0.1",  # private
        "127.0.0.1",  # loopback
        "::1",  # loopback v6
        "169.254.169.254",  # link-local / cloud metadata
        "fe80::1",  # link-local v6
        "100.64.0.1",  # CGNAT
        "fd00::1",  # ULA
        "0.0.0.0",  # unspecified  # noqa: S104
        "::ffff:127.0.0.1",  # v4-mapped loopback
    ],
)
async def test_wp7_non_public_resolution_blocked_without_connecting(
    ip: str, settings_factory: Callable[..., Settings]
) -> None:
    backend = FakeBackend({})
    fetcher, client = make_fetcher(
        settings_factory(), backend, SequenceResolver({"evil.example.com": [[ip]]})
    )
    async with client:
        assert await fetcher.fetch_window("http://evil.example.com/", CLAIM) == (FetchStatus.BLOCKED, None)
    assert backend.connects == []


async def test_wp7_mixed_public_and_private_answers_blocked(
    settings_factory: Callable[..., Settings],
) -> None:
    backend = FakeBackend({PUBLIC_A: http_response()})
    resolver = SequenceResolver({"split.example.com": [[PUBLIC_A, "10.1.2.3"]]})
    fetcher, client = make_fetcher(settings_factory(), backend, resolver)
    async with client:
        assert (await fetcher.fetch_window("http://split.example.com/", CLAIM))[0] == FetchStatus.BLOCKED
    assert backend.connects == []


@pytest.mark.parametrize(
    "target", ["http://127.0.0.1/", "http://[::1]/", "http://169.254.169.254/latest/meta-data/"]
)
async def test_wp7_literal_private_ip_url_blocked(
    target: str, settings_factory: Callable[..., Settings]
) -> None:
    backend = FakeBackend({})
    fetcher, client = make_fetcher(settings_factory(), backend, SequenceResolver({}))
    async with client:
        assert await fetcher.fetch_window(target, CLAIM) == (FetchStatus.BLOCKED, None)
    assert backend.connects == []


async def test_wp7_redirect_is_revalidated_and_repinned(settings_factory: Callable[..., Settings]) -> None:
    backend = FakeBackend(
        {
            PUBLIC_A: http_response(302, "", {"Location": "http://other.example.com/final"}),
            PUBLIC_B: http_response(),
        }
    )
    resolver = SequenceResolver({"news.example.com": [[PUBLIC_A]], "other.example.com": [[PUBLIC_B]]})
    fetcher, client = make_fetcher(settings_factory(), backend, resolver)
    async with client:
        assert (await fetcher.fetch_window("http://news.example.com/r", CLAIM))[0] == FetchStatus.OK
    assert resolver.calls == ["news.example.com", "other.example.com"]
    assert [ip for ip, _ in backend.connects] == [PUBLIC_A, PUBLIC_B]


@pytest.mark.parametrize(
    ("location", "resolves_to"),
    [
        ("http://internal.example.com/admin", "10.0.0.7"),
        ("http://169.254.169.254/latest/meta-data/", None),
        ("http://[::1]:80/", None),
        ("file:///etc/passwd", None),
    ],
)
async def test_wp7_redirect_to_non_public_target_blocked(
    location: str, resolves_to: str | None, settings_factory: Callable[..., Settings]
) -> None:
    backend = FakeBackend({PUBLIC_A: http_response(302, "", {"Location": location})})
    answers = {"news.example.com": [[PUBLIC_A]]}
    if resolves_to is not None:
        answers["internal.example.com"] = [[resolves_to]]
    fetcher, client = make_fetcher(settings_factory(), backend, SequenceResolver(answers))
    async with client:
        assert await fetcher.fetch_window("http://news.example.com/r", CLAIM) == (FetchStatus.BLOCKED, None)
    assert [ip for ip, _ in backend.connects] == [PUBLIC_A]  # the redirect target is never contacted


async def test_wp7_backend_refuses_unpinned_and_non_public_pins() -> None:
    backend = FakeBackend({})
    pinned = PinnedNetworkBackend(backend)
    with pytest.raises(httpcore.ConnectError):
        await pinned.connect_tcp("news.example.com", 443)  # no pin in this context
    with pytest.raises(httpcore.ConnectError):
        await pinned.connect_unix_socket("/var/run/docker.sock")
    assert backend.connects == []


async def test_wp7_pinned_client_bypasses_env_proxies(
    monkeypatch: pytest.MonkeyPatch, settings_factory: Callable[..., Settings]
) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://10.0.0.1:3128")
    monkeypatch.setenv("HTTPS_PROXY", "http://10.0.0.1:3128")
    backend = FakeBackend({PUBLIC_A: http_response()})
    fetcher, client = make_fetcher(
        settings_factory(), backend, SequenceResolver({"news.example.com": [[PUBLIC_A]]})
    )
    async with client:
        assert (await fetcher.fetch_window("http://news.example.com/x", CLAIM))[0] == FetchStatus.OK
    assert backend.connects == [(PUBLIC_A, 80)]


async def test_wp7_build_page_fetcher_uses_owned_pinned_client(
    settings_factory: Callable[..., Settings],
) -> None:
    async with httpx.AsyncClient() as shared:
        fetcher = build_page_fetcher(settings_factory(), shared)
    transport = fetcher._http._transport
    assert isinstance(transport, PinnedTransport)
    assert transport._pool._network_backend is transport.network_backend  # survives httpx upgrades
    await fetcher.aclose()
    assert fetcher._http.is_closed
