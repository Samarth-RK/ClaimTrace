"""WP2 — PageFetcher (DESIGN §11.4; UT-FET-01..03)."""

import asyncio
import ssl
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
import respx

from claimtrace_agent.config import Settings
from claimtrace_agent.models.common import FetchStatus
from claimtrace_agent.search.fetch import USER_AGENT, PageFetcher, build_page_fetcher
from claimtrace_agent.search.snapshot import SnapshotStore

pytestmark = pytest.mark.unit

SSL = ssl.create_default_context()  # one context per module: AsyncClient() reloads CA certs (slow)

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "search"
ARTICLE = (FIXTURES / "article.html").read_text(encoding="utf-8")
CLAIM = "Country Z unemployment fell to 4.1 percent in March"
PUBLIC = "93.184.216.34"


def resolver_for(table: dict[str, list[str]]) -> Callable[[str], "asyncio.Future[list[str]]"]:
    async def resolve(host: str) -> list[str]:
        if host not in table:
            raise OSError("no such host")
        return table[host]

    return resolve  # type: ignore[return-value]


def html_response(body: str = ARTICLE, ctype: str = "text/html; charset=utf-8") -> httpx.Response:
    return httpx.Response(200, headers={"content-type": ctype}, content=body.encode("utf-8"))


@respx.mock
async def test_ut_fet_01_ok_path(settings_factory: Callable[..., Settings]) -> None:
    route = respx.get("https://news.example.com/jobs").mock(return_value=html_response())
    async with httpx.AsyncClient(verify=SSL) as http:
        fetcher = PageFetcher(
            http,
            settings_factory(),
            snapshot=None,
            mode="off",
            resolver=resolver_for({"news.example.com": [PUBLIC]}),
        )
        status, window = await fetcher.fetch_window("https://news.example.com/jobs", CLAIM)
    assert status == FetchStatus.OK and window is not None
    assert "unemployment fell to 4.1 percent in March" in window
    for gone in ("should not appear", "Advertisement", "Copyright", "Sport"):
        assert gone not in window
    assert len(window) <= 1800
    assert route.calls.last.request.headers["User-Agent"] == USER_AGENT


@pytest.mark.parametrize("ctype", ["application/pdf", "image/png", "application/json", ""])
@respx.mock
async def test_ut_fet_01_content_type_rejected(ctype: str, settings_factory: Callable[..., Settings]) -> None:
    respx.get("https://news.example.com/x").mock(return_value=html_response(ctype=ctype))
    async with httpx.AsyncClient(verify=SSL) as http:
        fetcher = PageFetcher(
            http,
            settings_factory(),
            snapshot=None,
            mode="off",
            resolver=resolver_for({"news.example.com": [PUBLIC]}),
        )
        assert await fetcher.fetch_window("https://news.example.com/x", CLAIM) == (FetchStatus.BLOCKED, None)


@pytest.mark.parametrize("ctype", ["text/plain", "application/xhtml+xml"])
@respx.mock
async def test_ut_fet_01_other_text_types_ok(ctype: str, settings_factory: Callable[..., Settings]) -> None:
    respx.get("https://news.example.com/x").mock(return_value=html_response(ctype=ctype))
    async with httpx.AsyncClient(verify=SSL) as http:
        fetcher = PageFetcher(
            http,
            settings_factory(),
            snapshot=None,
            mode="off",
            resolver=resolver_for({"news.example.com": [PUBLIC]}),
        )
        status, _ = await fetcher.fetch_window("https://news.example.com/x", CLAIM)
    assert status == FetchStatus.OK


@respx.mock
async def test_ut_fet_01_byte_cap(settings_factory: Callable[..., Settings]) -> None:
    relevant = "<p>Country Z unemployment fell to 4.1 percent in March, officials said today.</p>" * 6
    tail = "<p>TAILMARKER " + "x" * 5000 + "</p>"
    respx.get("https://news.example.com/big").mock(return_value=html_response(relevant + tail))
    async with httpx.AsyncClient(verify=SSL) as http:
        fetcher = PageFetcher(
            http,
            settings_factory(fetch_max_bytes=len(relevant.encode()) + 10),
            snapshot=None,
            mode="off",
            resolver=resolver_for({"news.example.com": [PUBLIC]}),
        )
        status, window = await fetcher.fetch_window("https://news.example.com/big", CLAIM)
    assert status == FetchStatus.OK and window is not None and "TAILMARKER" not in window


@respx.mock
async def test_ut_fet_02_redirect_to_private_ip_blocked(settings_factory: Callable[..., Settings]) -> None:
    respx.get("https://news.example.com/r").mock(
        return_value=httpx.Response(302, headers={"location": "http://internal.example.com/admin"})
    )
    internal = respx.get("http://internal.example.com/admin").mock(return_value=html_response())
    resolver = resolver_for({"news.example.com": [PUBLIC], "internal.example.com": ["10.0.0.7"]})
    async with httpx.AsyncClient(verify=SSL) as http:
        fetcher = PageFetcher(http, settings_factory(), snapshot=None, mode="off", resolver=resolver)
        assert await fetcher.fetch_window("https://news.example.com/r", CLAIM) == (FetchStatus.BLOCKED, None)
    assert not internal.called


@respx.mock
async def test_ut_fet_02_redirect_to_literal_metadata_ip_and_scheme(
    settings_factory: Callable[..., Settings],
) -> None:
    respx.get("https://a.example.com/1").mock(
        return_value=httpx.Response(301, headers={"location": "http://169.254.169.254/latest/meta-data"})
    )
    respx.get("https://a.example.com/2").mock(
        return_value=httpx.Response(302, headers={"location": "file:///etc/passwd"})
    )
    async with httpx.AsyncClient(verify=SSL) as http:
        fetcher = PageFetcher(
            http,
            settings_factory(),
            snapshot=None,
            mode="off",
            resolver=resolver_for({"a.example.com": [PUBLIC]}),
        )
        assert (await fetcher.fetch_window("https://a.example.com/1", CLAIM))[0] == FetchStatus.BLOCKED
        assert (await fetcher.fetch_window("https://a.example.com/2", CLAIM))[0] == FetchStatus.BLOCKED
        # direct private targets are blocked before any request
        assert (await fetcher.fetch_window("http://127.0.0.1/", CLAIM))[0] == FetchStatus.BLOCKED
        assert (await fetcher.fetch_window("http://[::1]/", CLAIM))[0] == FetchStatus.BLOCKED
        assert (await fetcher.fetch_window("https://a.example.com:8443/", CLAIM))[0] == FetchStatus.BLOCKED


@respx.mock
async def test_ut_fet_02_public_redirect_followed_and_limit(
    settings_factory: Callable[..., Settings],
) -> None:
    respx.get("https://a.example.com/start").mock(
        return_value=httpx.Response(302, headers={"location": "/final"})
    )
    respx.get("https://a.example.com/final").mock(return_value=html_response())
    for i in range(5):
        respx.get(f"https://a.example.com/loop{i}").mock(
            return_value=httpx.Response(302, headers={"location": f"/loop{i + 1}"})
        )
    async with httpx.AsyncClient(verify=SSL) as http:
        fetcher = PageFetcher(
            http,
            settings_factory(),
            snapshot=None,
            mode="off",
            resolver=resolver_for({"a.example.com": [PUBLIC]}),
        )
        assert (await fetcher.fetch_window("https://a.example.com/start", CLAIM))[0] == FetchStatus.OK
        assert await fetcher.fetch_window("https://a.example.com/loop0", CLAIM) == (FetchStatus.FAILED, None)


@respx.mock
async def test_ut_fet_03_timeout_errors_not_useful(settings_factory: Callable[..., Settings]) -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(1.0)
        return html_response()

    respx.get("https://a.example.com/slow").mock(side_effect=slow)
    respx.get("https://a.example.com/err").mock(side_effect=httpx.ConnectError("refused"))
    respx.get("https://a.example.com/404").mock(return_value=httpx.Response(404))
    respx.get("https://a.example.com/bot").mock(
        return_value=html_response("<html><body><p>Just a moment... Checking your browser.</p></body></html>")
    )
    async with httpx.AsyncClient(verify=SSL) as http:
        fetcher = PageFetcher(
            http,
            settings_factory(fetch_timeout_s=0.05),
            snapshot=None,
            mode="off",
            resolver=resolver_for({"a.example.com": [PUBLIC]}),
        )
        assert await fetcher.fetch_window("https://a.example.com/slow", CLAIM) == (FetchStatus.FAILED, None)
        assert await fetcher.fetch_window("https://a.example.com/err", CLAIM) == (FetchStatus.FAILED, None)
        assert await fetcher.fetch_window("https://a.example.com/404", CLAIM) == (FetchStatus.FAILED, None)
        assert await fetcher.fetch_window("https://a.example.com/bot", CLAIM) == (
            FetchStatus.NOT_USEFUL,
            None,
        )
        assert await fetcher.fetch_window("https://unresolvable.example.com/", CLAIM) == (
            FetchStatus.FAILED,
            None,
        )


@respx.mock
async def test_ut_fet_03_snapshot_record_and_replay(
    settings_factory: Callable[..., Settings], tmp_path: Path
) -> None:
    route = respx.get("https://news.example.com/jobs").mock(return_value=html_response())
    store = SnapshotStore(tmp_path)
    resolver = resolver_for({"news.example.com": [PUBLIC]})
    async with httpx.AsyncClient(verify=SSL) as http:
        recorder = PageFetcher(http, settings_factory(), snapshot=store, mode="record", resolver=resolver)
        recorded = await recorder.fetch_window("https://news.example.com/jobs", CLAIM)
        replayer = PageFetcher(http, settings_factory(), snapshot=store, mode="replay", resolver=resolver)
        replayed = await replayer.fetch_window("https://news.example.com/jobs?utm_source=x", CLAIM)
        miss = await replayer.fetch_window("https://news.example.com/other", CLAIM)
    assert recorded[0] == FetchStatus.OK and replayed == recorded
    assert miss == (FetchStatus.SNAPSHOT_MISS, None)
    assert route.call_count == 1


async def test_build_page_fetcher(settings_factory: Callable[..., Settings], tmp_path: Path) -> None:
    async with httpx.AsyncClient(verify=SSL) as http:
        off = build_page_fetcher(settings_factory(), http)
        replay = build_page_fetcher(settings_factory(snapshot_mode="replay", snapshot_dir=tmp_path), http)
    assert off.snapshot is None and off.mode == "off"
    assert replay.snapshot is not None and replay.snapshot.root == tmp_path / "default"
