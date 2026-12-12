"""WP2 — SearchService fallback chain and snapshot record/replay (DESIGN §11.1, §13.3;
UT-SRCH-03, UT-SRCH-05)."""

import json
import ssl
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from claimtrace_agent.config import Settings
from claimtrace_agent.errors import AllBackendsFailed, SearchError
from claimtrace_agent.models.common import SearchBackendName
from claimtrace_agent.models.domain import SearchHit
from claimtrace_agent.search.service import SearchService, build_search_service
from claimtrace_agent.search.snapshot import SnapshotStore

pytestmark = pytest.mark.unit

SSL = ssl.create_default_context()  # one context per module: AsyncClient() reloads CA certs (slow)

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)


def hit(n: int, backend: SearchBackendName) -> SearchHit:
    return SearchHit(
        url=f"https://site{n}.example.org/a",
        title=f"T{n}",
        snippet="a snippet long enough to keep",
        domain=f"site{n}.example.org",
        published_at=NOW,
        position=n,
        backend=backend,
    )


class FakeBackend:
    def __init__(self, name: SearchBackendName, outcome: list[SearchHit] | Exception) -> None:
        self.name = name
        self.outcome = outcome
        self.calls: list[tuple[str, int]] = []

    async def search(self, query: str, *, max_results: int) -> list[SearchHit]:
        self.calls.append((query, max_results))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return list(self.outcome)


SERPER, TAVILY, BRAVE = SearchBackendName.SERPER, SearchBackendName.TAVILY, SearchBackendName.BRAVE


async def test_ut_srch_03_first_backend_wins() -> None:
    a = FakeBackend(SERPER, [hit(1, SERPER)])
    b = FakeBackend(TAVILY, [hit(2, TAVILY)])
    counted: list[str] = []
    svc = SearchService([a, b], snapshot=None, mode="off", trace_counter=counted.append)
    hits, backend, snap = await svc.search("q", max_results=8)
    assert (backend, snap, [h.url for h in hits]) == (SERPER, False, ["https://site1.example.org/a"])
    assert b.calls == [] and a.calls == [("q", 8)]
    assert counted == ["serper:ok"]
    assert svc.primary_backend == SERPER


async def test_ut_srch_03_fallback_order_and_error_counting() -> None:
    a = FakeBackend(SERPER, SearchError(SERPER, "rate_limited", "429"))
    b = FakeBackend(TAVILY, RuntimeError("bug"))
    c = FakeBackend(BRAVE, [hit(3, BRAVE)])
    counted: list[str] = []
    svc = SearchService([a, b, c], snapshot=None, mode="off", trace_counter=counted.append)
    hits, backend, _ = await svc.search("q", max_results=5)
    assert backend == BRAVE and len(hits) == 1
    assert counted == ["serper:rate_limited", "tavily:unavailable", "brave:ok"]


async def test_ut_srch_03_empty_result_is_success() -> None:
    a = FakeBackend(SERPER, [])
    b = FakeBackend(TAVILY, [hit(2, TAVILY)])
    svc = SearchService([a, b], snapshot=None, mode="off")
    assert await svc.search("q", max_results=8) == ([], SERPER, False)
    assert b.calls == []


async def test_ut_srch_03_all_backends_failed() -> None:
    a = FakeBackend(SERPER, SearchError(SERPER, "timeout", "t"))
    b = FakeBackend(BRAVE, SearchError(BRAVE, "auth", "401"))
    svc = SearchService([a, b], snapshot=None, mode="off")
    with pytest.raises(AllBackendsFailed) as info:
        await svc.search("q", max_results=8)
    assert [(e.backend, e.kind) for e in info.value.errors] == [(SERPER, "timeout"), (BRAVE, "auth")]
    with pytest.raises(AllBackendsFailed):
        await SearchService([], snapshot=None, mode="off").search("q", max_results=8)


async def test_ut_srch_03_counter_errors_never_break_search() -> None:
    def broken(_: str) -> None:
        raise ValueError("metrics down")

    svc = SearchService(
        [FakeBackend(SERPER, [hit(1, SERPER)])], snapshot=None, mode="off", trace_counter=broken
    )
    hits, _, _ = await svc.search("q", max_results=8)
    assert len(hits) == 1


async def test_ut_srch_03_build_skips_keyless_backends(settings_factory: Callable[..., Settings]) -> None:
    settings = settings_factory(
        search_backends="brave,serper,tavily", serper_api_key="s-key", brave_api_key="b-key"
    )
    async with httpx.AsyncClient(verify=SSL) as http:
        svc = build_search_service(settings, http)
        await svc.aclose()
    assert [b.name for b in svc.backends] == [BRAVE, SERPER]
    assert svc.snapshot is None and svc.mode == "off"
    none = settings_factory()
    async with httpx.AsyncClient(verify=SSL) as http:
        assert build_search_service(none, http).backends == []


async def test_build_with_snapshot_dir(settings_factory: Callable[..., Settings], tmp_path: Path) -> None:
    settings = settings_factory(snapshot_mode="replay", snapshot_dir=tmp_path, snapshot_set="demo")
    async with httpx.AsyncClient(verify=SSL) as http:
        svc = build_search_service(settings, http)
    assert svc.snapshot is not None and svc.snapshot.root == tmp_path / "demo"


def test_snapshot_mode_requires_store() -> None:
    with pytest.raises(ValueError, match="SnapshotStore"):
        SearchService([], snapshot=None, mode="replay")


async def test_ut_srch_05_record_then_replay_identical(tmp_path: Path) -> None:
    store = SnapshotStore(tmp_path)
    live = FakeBackend(SERPER, [hit(1, SERPER), hit(2, SERPER)])
    recorder = SearchService([live], snapshot=store, mode="record")
    recorded, backend, snap = await recorder.search("Country Z jobs", max_results=8)
    assert (backend, snap) == (SERPER, False)
    assert store.stats["writes"] == 1

    offline = FakeBackend(SERPER, SearchError(SERPER, "unavailable", "should not be called"))
    replayer = SearchService([offline], snapshot=store, mode="replay")
    replayed, backend2, snap2 = await replayer.search("  country z   JOBS ", max_results=8)  # normalised key
    assert (backend2, snap2) == (SearchBackendName.SNAPSHOT, True)
    assert [h.model_dump() for h in replayed] == [h.model_dump() for h in recorded]
    assert offline.calls == []


async def test_ut_srch_05_replay_miss_is_empty_and_counted(tmp_path: Path) -> None:
    store = SnapshotStore(tmp_path)
    live = FakeBackend(SERPER, [hit(1, SERPER)])
    svc = SearchService([live], snapshot=store, mode="replay")
    assert await svc.search("never recorded", max_results=8) == ([], SearchBackendName.SNAPSHOT, False)
    assert live.calls == []
    assert store.stats["misses"] == 1
    # different max_results is a different key
    await SearchService([live], snapshot=store, mode="record").search("q", max_results=8)
    assert (await svc.search("q", max_results=5))[2] is False


async def test_ut_srch_05_replay_or_live_records_on_miss(tmp_path: Path) -> None:
    store = SnapshotStore(tmp_path)
    live = FakeBackend(TAVILY, [hit(4, TAVILY)])
    svc = SearchService([live], snapshot=store, mode="replay_or_live")
    first = await svc.search("q", max_results=8)
    second = await svc.search("q", max_results=8)
    assert first[1:] == (TAVILY, False)
    assert second[1:] == (SearchBackendName.SNAPSHOT, True)
    assert len(live.calls) == 1


def test_ut_srch_05_atomic_write_and_layout(tmp_path: Path) -> None:
    store = SnapshotStore(tmp_path / "set")
    key = store.search_key("q", 8)
    assert key.startswith("search/") and len(key.split("/")[1]) == 32
    store.put(key, {"query": "q", "max_results": 8, "backend": "serper", "hits": []})
    files = list((tmp_path / "set" / "search").iterdir())
    assert [f.suffix for f in files] == [".json"]  # no stray temp files
    assert json.loads(files[0].read_text(encoding="utf-8"))["query"] == "q"
    store.put(key, {"query": "q2", "max_results": 8, "backend": "serper", "hits": []})
    assert store.get(key) == {"query": "q2", "max_results": 8, "backend": "serper", "hits": []}
    fkey = store.fetch_key("https://Example.com/a/?utm_source=x#frag")
    assert fkey == store.fetch_key("https://example.com/a")
    assert fkey.startswith("fetch/")
    with pytest.raises(ValueError):
        store.get("../../etc/passwd")
    corrupt = store.search_key("corrupt", 8)
    (tmp_path / "set" / corrupt).with_suffix(".json").write_text("{not json", encoding="utf-8")
    assert store.get(corrupt) is None
