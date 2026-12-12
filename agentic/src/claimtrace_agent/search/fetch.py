"""PageFetcher (DESIGN §11.4): SSRF-guarded page fetch + claim-relevant window extraction.

v1: C:/Claude/ClaimTrace/app/agents/evidence_retrieval.py (_fetch_page_content,
_augment_sources). CHANGED: SSRF protection (L-33): scheme/port/userinfo policy, every resolved
IP must be public, manual redirects (≤ 3) re-checked at each hop, byte cap, content-type check.
DNS-rebinding window (amendment WP2-8) closed by WP7 (DESIGN §0 wp7.3): `build_page_fetcher` gives
the fetcher its own client whose transport connects only to the IP this module validated for the
current hop (`PinnedNetworkBackend`). The URL is unchanged, so the Host header, TLS SNI and
certificate verification still use the hostname.
"""

import asyncio
import socket
import zlib
from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextvars import ContextVar
from typing import Literal
from urllib.parse import urljoin

import httpcore
import httpx

from claimtrace_agent.config import Settings
from claimtrace_agent.deterministic.text import (
    claim_keywords,
    content_is_useful,
    extract_relevant_window,
    strip_html,
)
from claimtrace_agent.deterministic.urls import (
    check_url_allowed,
    check_url_shape,
    is_public_ip,
    literal_ip_host,
)
from claimtrace_agent.errors import FetchBlocked
from claimtrace_agent.models.common import FetchStatus
from claimtrace_agent.search.snapshot import SnapshotStore

USER_AGENT = "ClaimTrace/2.0 (+fact-checking research)"
MAX_REDIRECTS = 3
HTML_SLICE_CHARS = 80_000  # DESIGN §11.4 — strip_html(body[:80_000])
ALLOWED_CONTENT_TYPES = ("text/html", "text/plain", "application/xhtml")
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})

Resolver = Callable[[str], Awaitable[list[str]]]
FetchMode = Literal["off", "record", "replay", "replay_or_live"]


# DESIGN §11.4 — default resolver: the event loop's getaddrinfo (unique IPs, scope ids dropped).
async def system_resolver(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for info in infos:
        ip = str(info[4][0]).split("%", 1)[0]
        if ip not in ips:
            ips.append(ip)
    return ips


class _Failed(Exception):
    """Internal: fetch failed (status, network, redirects)."""


class _Redirect(Exception):
    """Internal: a 3xx hop with this Location (re-validated by the caller)."""

    def __init__(self, location: str) -> None:
        super().__init__("redirect")
        self.location = location


# DESIGN §11.4, §0 wp7.3 — host (IDNA, lower-case) → the IP validated for the current hop. Set by
# PageFetcher around each request; read by PinnedNetworkBackend in the same task.
_PINNED_IPS: ContextVar[Mapping[str, str] | None] = ContextVar("claimtrace_pinned_ips", default=None)


class PinnedNetworkBackend(httpcore.AsyncNetworkBackend):  # DESIGN §11.4, §0 wp7.3
    """Connects to the pre-validated IP for a host instead of resolving DNS again.

    A host with no pin for the current task is refused, and so is a pin that is not a public IP,
    so this transport can never reach an address PageFetcher did not check. TLS (SNI and the
    certificate check) still uses the hostname: httpcore passes the URL host to `start_tls`.
    """

    def __init__(self, inner: httpcore.AsyncNetworkBackend | None = None) -> None:
        self._inner = inner or httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 — httpcore interface
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        pins = _PINNED_IPS.get()
        ip = pins.get(host.lower()) if pins is not None else None
        if ip is None:
            raise httpcore.ConnectError("refused: host was not validated for this request")
        if not is_public_ip(ip):
            raise httpcore.ConnectError("refused: pinned address is not public")
        return await self._inner.connect_tcp(
            ip, port, timeout=timeout, local_address=local_address, socket_options=socket_options
        )

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109 — httpcore interface
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("refused: unix sockets are not allowed")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class PinnedTransport(httpx.AsyncHTTPTransport):  # DESIGN §11.4, §0 wp7.3
    """httpx transport whose connection pool uses PinnedNetworkBackend (no proxies, no env)."""

    def __init__(self, *, inner: httpcore.AsyncNetworkBackend | None = None) -> None:
        super().__init__(trust_env=False)
        old = self._pool  # httpx builds a plain pool (no proxy); rebuild it with our backend
        assert isinstance(old, httpcore.AsyncConnectionPool)  # noqa: S101
        self.network_backend = PinnedNetworkBackend(inner)
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=old._ssl_context,  # httpx's verified (certifi) context
            max_connections=old._max_connections,
            max_keepalive_connections=old._max_keepalive_connections,
            keepalive_expiry=old._keepalive_expiry,
            network_backend=self.network_backend,
        )


# DESIGN §11.4, §0 wp7.3 — the fetcher's own client: pinned transport, trust_env off (no proxy).
def build_pinned_client(
    settings: Settings, *, inner: httpcore.AsyncNetworkBackend | None = None
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=PinnedTransport(inner=inner),
        timeout=httpx.Timeout(settings.fetch_timeout_s),
        follow_redirects=False,
        trust_env=False,
    )


def _pin_key(url: str) -> str:
    # httpcore hands the backend the URL's raw (IDNA-encoded) host, without IPv6 brackets.
    return httpx.URL(url).raw_host.decode("ascii").lower()


class PageFetcher:  # DESIGN §11.4
    # DESIGN §11.4 — resolver injectable for tests
    def __init__(
        self,
        http: httpx.AsyncClient,
        settings: Settings,
        *,
        snapshot: SnapshotStore | None,
        mode: FetchMode,
        resolver: Resolver | None = None,
        owns_http: bool = False,
    ) -> None:
        if mode != "off" and snapshot is None:
            raise ValueError(f"snapshot mode {mode!r} needs a SnapshotStore")
        self._http = http
        self._settings = settings
        self.snapshot = snapshot
        self.mode: FetchMode = mode
        self._resolver: Resolver = resolver or system_resolver
        self._owns_http = owns_http

    # DESIGN §10.1 — close the client this fetcher owns (build_page_fetcher's pinned client)
    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    # DESIGN §11.4 — (OK, window) or (FAILED|BLOCKED|NOT_USEFUL|SNAPSHOT_MISS, None). Never raises
    # (CancelledError excepted).
    async def fetch_window(self, url: str, claim_text: str) -> tuple[FetchStatus, str | None]:
        # §0 AUDIT-COR-M-1: snapshots store the claim-independent stripped page text (key stays
        # URL-only); the claim-specific window and usefulness are recomputed on replay, so two
        # claims sharing a URL never see each other's window. Legacy {window} entries replay as-is.
        key = self.snapshot.fetch_key(url) if self.snapshot is not None else None
        if self.snapshot is not None and key is not None and self.mode in ("replay", "replay_or_live"):
            stored = self.snapshot.get(key)
            if stored is not None:
                return self._from_snapshot(stored, claim_text)
            if self.mode == "replay":
                return FetchStatus.SNAPSHOT_MISS, None
        status, text = await self._live_text(url)
        if self.snapshot is not None and key is not None and self.mode in ("record", "replay_or_live"):
            try:
                self.snapshot.put(key, {"url": url, "status": status.value, "text": text})
            except OSError:
                pass
        if status != FetchStatus.OK or text is None:
            return status, None
        return self._window_for(text, claim_text)

    def _window_for(self, text: str, claim_text: str) -> tuple[FetchStatus, str | None]:
        # DESIGN §11.4 — claim-specific window + usefulness check
        window = extract_relevant_window(text, claim_text, self._settings.content_window_chars)
        if not content_is_useful(window, claim_keywords(claim_text)):
            return FetchStatus.NOT_USEFUL, None
        return FetchStatus.OK, window

    def _from_snapshot(self, stored: dict[str, object], claim_text: str) -> tuple[FetchStatus, str | None]:
        # DESIGN §13.3 — {url, status, text} (AUDIT-COR-M-1) or legacy {url, status, window};
        # malformed entries replay as FAILED.
        try:
            status = FetchStatus(str(stored.get("status")))
        except ValueError:
            return FetchStatus.FAILED, None
        text = stored.get("text")
        if isinstance(text, str):
            return self._window_for(text, claim_text) if status == FetchStatus.OK else (status, None)
        window = stored.get("window")
        return status, (window if isinstance(window, str) else None)

    async def _live_text(self, url: str) -> tuple[FetchStatus, str | None]:
        # DESIGN §11.4 — (OK, stripped page text) or (FAILED|BLOCKED, None)
        try:
            async with asyncio.timeout(self._settings.fetch_timeout_s):
                body = await self._get_body(url)
        except FetchBlocked:
            return FetchStatus.BLOCKED, None
        except (TimeoutError, _Failed, httpx.HTTPError, OSError, UnicodeError, ValueError, zlib.error):
            return FetchStatus.FAILED, None
        except asyncio.CancelledError:
            raise
        except Exception:
            return FetchStatus.FAILED, None
        return FetchStatus.OK, strip_html(body[:HTML_SLICE_CHARS])

    async def _check(self, url: str) -> str:
        # DESIGN §11.4 / §12.8 — literal-IP hosts checked directly, others resolved first.
        # Returns the validated IP the connection is pinned to (§0 wp7.3).
        check_url_shape(url)
        literal = literal_ip_host(url)
        if literal is not None:
            check_url_allowed(url, [literal])
            return literal
        host = httpx.URL(url).host
        try:
            ips = await self._resolver(host)
        except (OSError, UnicodeError) as exc:
            raise _Failed("dns") from exc
        check_url_allowed(url, ips)
        return ips[0]

    async def _get_body(self, url: str) -> str:
        current = url
        for _hop in range(MAX_REDIRECTS + 1):
            pinned_ip = await self._check(current)
            token = _PINNED_IPS.set({_pin_key(current): pinned_ip})
            try:
                return await self._request(current)
            except _Redirect as redirect:
                current = urljoin(current, redirect.location)
            finally:
                _PINNED_IPS.reset(token)
        raise _Failed("too many redirects")

    async def _request(self, current: str) -> str:
        # one hop; raises _Redirect for a 3xx with a Location
        async with self._http.stream(
            "GET",
            current,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,text/plain;q=0.9,*/*;q=0.1",
                "Accept-Encoding": "identity",
            },
            follow_redirects=False,
        ) as resp:
            if resp.status_code in _REDIRECT_CODES:
                location = resp.headers.get("location")
                if not location:
                    raise _Failed("redirect without location")
                raise _Redirect(location)
            if resp.status_code != 200:
                raise _Failed(f"HTTP {resp.status_code}")
            ctype = resp.headers.get("content-type", "").lower().strip()
            if not ctype.startswith(ALLOWED_CONTENT_TYPES):
                raise FetchBlocked("content-type not allowed")
            # §0 AUDIT-SEC-M-4: we ask for identity, but a server may still compress. Inflate
            # incrementally with max_length so decoded bytes never exceed the cap, and cap the
            # raw (compressed) bytes read as well. Encodings we cannot bound are refused.
            decoder = _decoder_for(resp.headers.get("content-encoding", ""))
            chunks: list[bytes] = []
            size = 0
            raw_size = 0
            cap = self._settings.fetch_max_bytes
            async for raw in resp.aiter_raw():
                raw_size += len(raw)
                room = cap - size
                data = raw[:room] if decoder is None else decoder.decompress(raw, room)
                chunks.append(data)
                size += len(data)
                if size >= cap or raw_size >= cap:
                    break
            encoding = resp.charset_encoding or "utf-8"
            try:
                return b"".join(chunks).decode(encoding, errors="replace")
            except LookupError:
                return b"".join(chunks).decode("utf-8", errors="replace")


# §0 AUDIT-SEC-M-4 — bounded decoders for the encodings httpx would otherwise inflate whole
def _decoder_for(content_encoding: str) -> "zlib._Decompress | None":
    enc = content_encoding.strip().lower()
    if enc in ("", "identity"):
        return None
    if enc in ("gzip", "x-gzip"):
        return zlib.decompressobj(16 + zlib.MAX_WBITS)
    if enc == "deflate":
        return zlib.decompressobj()
    raise _Failed("unsupported content-encoding")


# DESIGN §4.1 — PageFetcher from settings; snapshot store shared layout with SearchService.
# §0 wp7.3: the fetcher gets its own DNS-pinned client (closed by PageFetcher.aclose); the shared
# `http` client (search backends) is not used for page fetches.
def build_page_fetcher(settings: Settings, http: httpx.AsyncClient) -> PageFetcher:
    del http  # kept for the §4.1 signature; page fetches never use the shared client
    snapshot = None
    if settings.snapshot_mode != "off":
        snapshot = SnapshotStore(settings.snapshot_dir / settings.snapshot_set)
    return PageFetcher(
        build_pinned_client(settings),
        settings,
        snapshot=snapshot,
        mode=settings.snapshot_mode,
        owns_http=True,
    )
