"""Audit remediation — PageFetcher (SECURITY M-4, CORRECTNESS M-1)."""

import gzip
import ssl
import tracemalloc
import zlib
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx
import pytest
import respx

from claimtrace_agent.config import Settings
from claimtrace_agent.models.common import FetchStatus
from claimtrace_agent.search.fetch import PageFetcher
from claimtrace_agent.search.snapshot import SnapshotStore

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "search"
ARTICLE = (FIXTURES / "article.html").read_text(encoding="utf-8")
PUBLIC = "93.184.216.34"


def resolver_for(table: dict[str, list[str]]) -> Callable[[str], Awaitable[list[str]]]:
    async def resolve(host: str) -> list[str]:
        if host not in table:
            raise OSError("no such host")
        return table[host]

    return resolve


pytestmark = pytest.mark.unit

SSL = ssl.create_default_context()
URL = "https://news.example.com/bomb"


def _fetcher(http: httpx.AsyncClient, settings: Settings, **kw: object) -> PageFetcher:
    return PageFetcher(
        http,
        settings,
        snapshot=kw.get("snapshot"),  # type: ignore[arg-type]
        mode=kw.get("mode", "off"),  # type: ignore[arg-type]
        resolver=resolver_for({"news.example.com": [PUBLIC]}),
    )


# AUDIT-SEC-M-4 — a gzip bomb must never be inflated past the decoded byte cap
@pytest.mark.parametrize("encoding", ["gzip", "deflate"])
async def test_audit_sec_m4_decompression_bomb_is_bounded(
    encoding: str, settings_factory: Callable[..., Settings]
) -> None:
    payload = b"<html><body>" + b"0" * (60 * 1024 * 1024) + b"</body></html>"
    body = gzip.compress(payload, 9) if encoding == "gzip" else zlib.compress(payload, 9)
    del payload
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "text/html", "content-encoding": encoding},
            stream=httpx.ByteStream(body),
        )

    settings = settings_factory()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        fetcher = _fetcher(http, settings)
        tracemalloc.start()
        try:
            status, _ = await fetcher.fetch_window(URL, "Country Z unemployment fell")
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
    assert status in (FetchStatus.NOT_USEFUL, FetchStatus.FAILED)
    # inflating the whole body would peak at >= 60 MB; the cap is fetch_max_bytes (1.5 MB)
    assert peak < 6 * settings.fetch_max_bytes, f"peak {peak} bytes"
    assert seen[-1].headers["accept-encoding"] == "identity"


# AUDIT-SEC-M-4 — compressed bytes are capped too (a huge compressed body is cut off)
@respx.mock
async def test_audit_sec_m4_compressed_bytes_capped(settings_factory: Callable[..., Settings]) -> None:
    settings = settings_factory(fetch_max_bytes=4096)
    noise = bytes(range(256)) * 400  # ~100 KB that compresses badly
    body = gzip.compress(b"<p>" + noise + b"</p>")
    respx.get(URL).mock(
        return_value=httpx.Response(
            200, headers={"content-type": "text/html", "content-encoding": "gzip"}, content=body
        )
    )
    async with httpx.AsyncClient(verify=SSL) as http:
        fetcher = _fetcher(http, settings)
        got = await fetcher._get_body(URL)
    assert len(got.encode("utf-8", errors="ignore")) <= 4096 * 4


# AUDIT-SEC-M-4 — ordinary gzip pages still decode
@respx.mock
async def test_audit_sec_m4_plain_gzip_page_still_works(settings_factory: Callable[..., Settings]) -> None:
    respx.get(URL).mock(
        return_value=httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8", "content-encoding": "gzip"},
            content=gzip.compress(ARTICLE.encode("utf-8")),
        )
    )
    async with httpx.AsyncClient(verify=SSL) as http:
        status, window = await _fetcher(http, settings_factory()).fetch_window(
            URL, "Country Z unemployment fell to 4.1 percent in March"
        )
    assert status == FetchStatus.OK and window is not None
    assert "4.1 percent" in window


# AUDIT-SEC-M-4 — encodings we cannot bound (br, zstd) are refused
@respx.mock
async def test_audit_sec_m4_unknown_encoding_refused(settings_factory: Callable[..., Settings]) -> None:
    respx.get(URL).mock(
        return_value=httpx.Response(
            200, headers={"content-type": "text/html", "content-encoding": "br"}, content=b"\x00" * 64
        )
    )
    async with httpx.AsyncClient(verify=SSL) as http:
        status, _ = await _fetcher(http, settings_factory()).fetch_window(URL, "anything here at all")
    assert status == FetchStatus.FAILED


# AUDIT-COR-M-1 — record with claim A then claim B; replay for A must give A's window
@respx.mock
async def test_audit_cor_m1_fetch_snapshot_is_claim_correct(
    tmp_path: Path, settings_factory: Callable[..., Settings]
) -> None:
    page = (
        "<html><body><p>"
        + ("Filler sentence about nothing in particular. " * 60)
        + "</p><p>Tariffs on steel imports rose to 25 percent in 2018 according to officials.</p><p>"
        + ("More unrelated filler words appear here. " * 60)
        + "</p><p>Container ports handled record volumes of cargo shipments last year.</p><p>"
        + ("Even more filler text for spacing purposes. " * 60)
        + "</p></body></html>"
    )
    respx.get(URL).mock(return_value=httpx.Response(200, headers={"content-type": "text/html"}, content=page))
    claim_a = "Tariffs on steel imports rose to 25 percent in 2018"
    claim_b = "Container ports handled record volumes of cargo shipments"
    store = SnapshotStore(tmp_path)
    settings = settings_factory(content_window_chars=400)
    async with httpx.AsyncClient(verify=SSL) as http:
        rec = _fetcher(http, settings, snapshot=store, mode="record")
        live_a = await rec.fetch_window(URL, claim_a)
        live_b = await rec.fetch_window(URL, claim_b)
    assert live_a[1] is not None and "Tariffs" in live_a[1]
    assert live_b[1] is not None and "Container ports" in live_b[1]
    async with httpx.AsyncClient(verify=SSL) as http:
        rep = _fetcher(http, settings, snapshot=store, mode="replay")
        assert await rep.fetch_window(URL, claim_a) == live_a
        assert await rep.fetch_window(URL, claim_b) == live_b


# AUDIT-COR-M-1 — legacy {url,status,window} entries still replay unchanged
async def test_audit_cor_m1_legacy_window_entries_replay(
    tmp_path: Path, settings_factory: Callable[..., Settings]
) -> None:
    store = SnapshotStore(tmp_path)
    store.put(store.fetch_key(URL), {"url": URL, "status": "ok", "window": "legacy window text"})
    async with httpx.AsyncClient(verify=SSL) as http:
        rep = _fetcher(http, settings_factory(), snapshot=store, mode="replay")
        assert await rep.fetch_window(URL, "any claim") == (FetchStatus.OK, "legacy window text")
