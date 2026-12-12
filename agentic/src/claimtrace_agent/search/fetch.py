"""PageFetcher (DESIGN §11.4): SSRF-guarded page fetch + claim-relevant window extraction.

v1: C:/Claude/ClaimTrace/app/agents/evidence_retrieval.py (_fetch_page_content,
_augment_sources). CHANGED: SSRF protection (L-33): scheme/port/userinfo policy, every resolved
IP must be public, manual redirects (≤ 3) re-checked at each hop, byte cap, content-type check.
Known limit: the IP check and httpx's own connection resolve DNS separately (TOCTOU / DNS
rebinding window); see amendment WP2-8.
"""

import asyncio
import socket
from collections.abc import Awaitable, Callable
from typing import Literal
from urllib.parse import urljoin

import httpx

from claimtrace_agent.config import Settings
from claimtrace_agent.deterministic.text import (
    claim_keywords,
    content_is_useful,
    extract_relevant_window,
    strip_html,
)
from claimtrace_agent.deterministic.urls import check_url_allowed, check_url_shape, literal_ip_host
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
    ) -> None:
        if mode != "off" and snapshot is None:
            raise ValueError(f"snapshot mode {mode!r} needs a SnapshotStore")
        self._http = http
        self._settings = settings
        self.snapshot = snapshot
        self.mode: FetchMode = mode
        self._resolver: Resolver = resolver or system_resolver

    # DESIGN §11.4 — (OK, window) or (FAILED|BLOCKED|NOT_USEFUL|SNAPSHOT_MISS, None). Never raises
    # (CancelledError excepted).
    async def fetch_window(self, url: str, claim_text: str) -> tuple[FetchStatus, str | None]:
        key = self.snapshot.fetch_key(url) if self.snapshot is not None else None
        if self.snapshot is not None and key is not None and self.mode in ("replay", "replay_or_live"):
            stored = self.snapshot.get(key)
            if stored is not None:
                return _from_snapshot(stored)
            if self.mode == "replay":
                return FetchStatus.SNAPSHOT_MISS, None
        status, window = await self._live(url, claim_text)
        if self.snapshot is not None and key is not None and self.mode in ("record", "replay_or_live"):
            try:
                self.snapshot.put(key, {"url": url, "status": status.value, "window": window})
            except OSError:
                pass
        return status, window

    async def _live(self, url: str, claim_text: str) -> tuple[FetchStatus, str | None]:
        try:
            async with asyncio.timeout(self._settings.fetch_timeout_s):
                body = await self._get_body(url)
        except FetchBlocked:
            return FetchStatus.BLOCKED, None
        except (TimeoutError, _Failed, httpx.HTTPError, OSError, UnicodeError, ValueError):
            return FetchStatus.FAILED, None
        except asyncio.CancelledError:
            raise
        except Exception:
            return FetchStatus.FAILED, None
        text = strip_html(body[:HTML_SLICE_CHARS])
        window = extract_relevant_window(text, claim_text, self._settings.content_window_chars)
        if not content_is_useful(window, claim_keywords(claim_text)):
            return FetchStatus.NOT_USEFUL, None
        return FetchStatus.OK, window

    async def _check(self, url: str) -> None:
        # DESIGN §11.4 / §12.8 — literal-IP hosts checked directly, others resolved first.
        check_url_shape(url)
        literal = literal_ip_host(url)
        if literal is not None:
            check_url_allowed(url, [literal])
            return
        host = httpx.URL(url).host
        try:
            ips = await self._resolver(host)
        except (OSError, UnicodeError) as exc:
            raise _Failed("dns") from exc
        check_url_allowed(url, ips)

    async def _get_body(self, url: str) -> str:
        current = url
        for _hop in range(MAX_REDIRECTS + 1):
            await self._check(current)
            async with self._http.stream(
                "GET",
                current,
                headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain;q=0.9,*/*;q=0.1"},
                follow_redirects=False,
            ) as resp:
                if resp.status_code in _REDIRECT_CODES:
                    location = resp.headers.get("location")
                    if not location:
                        raise _Failed("redirect without location")
                    current = urljoin(current, location)
                    continue
                if resp.status_code != 200:
                    raise _Failed(f"HTTP {resp.status_code}")
                ctype = resp.headers.get("content-type", "").lower().strip()
                if not ctype.startswith(ALLOWED_CONTENT_TYPES):
                    raise FetchBlocked("content-type not allowed")
                chunks: list[bytes] = []
                size = 0
                cap = self._settings.fetch_max_bytes
                async for chunk in resp.aiter_bytes():
                    room = cap - size
                    if room <= 0:
                        break
                    chunks.append(chunk[:room])
                    size += min(len(chunk), room)
                    if size >= cap:
                        break
                encoding = resp.charset_encoding or "utf-8"
                try:
                    return b"".join(chunks).decode(encoding, errors="replace")
                except LookupError:
                    return b"".join(chunks).decode("utf-8", errors="replace")
        raise _Failed("too many redirects")


def _from_snapshot(stored: dict[str, object]) -> tuple[FetchStatus, str | None]:
    # DESIGN §13.3 — {url, status, window}; malformed entries replay as FAILED.
    try:
        status = FetchStatus(str(stored.get("status")))
    except ValueError:
        return FetchStatus.FAILED, None
    window = stored.get("window")
    return status, (window if isinstance(window, str) else None)


# DESIGN §4.1 — PageFetcher from settings; snapshot store shared layout with SearchService.
def build_page_fetcher(settings: Settings, http: httpx.AsyncClient) -> PageFetcher:
    snapshot = None
    if settings.snapshot_mode != "off":
        snapshot = SnapshotStore(settings.snapshot_dir / settings.snapshot_set)
    return PageFetcher(http, settings, snapshot=snapshot, mode=settings.snapshot_mode)
