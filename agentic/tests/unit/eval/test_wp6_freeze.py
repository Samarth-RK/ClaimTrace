"""WP6 level-2 bundle freeze/replay and snapshot-set verification (DESIGN §13.3; EV-06)."""

import hashlib
import json
from pathlib import Path

import pytest
from wp6_fakes import make_bundle

from claimtrace_agent.eval.freeze import (
    BundleRecorder,
    BundleStore,
    FrozenBundles,
    bundle_key,
    load_bundles,
    verify_snapshot_set,
)
from claimtrace_agent.eval.golden import normalize_for_match
from claimtrace_agent.models.common import ClaimType
from claimtrace_agent.models.domain import Claim

pytestmark = pytest.mark.eval


def _claim(text: str) -> Claim:
    return Claim(id="c1", text=text, type=ClaimType.OTHER, verbatim_span=text[:20], literal_core=text)


def test_wp6_bundle_key_is_stable_and_normalised() -> None:
    assert bundle_key("abc def ghi") == hashlib.sha256(b"abc def ghi").hexdigest()[:16]
    base = bundle_key("Global warming stopped after 1998.")
    assert bundle_key("  global   WARMING stopped after 1998. ") == base
    assert bundle_key("Global warming stopped after 1998.​") == base
    assert bundle_key("Global warming stopped after 1999.") != base
    assert len(base) == 16 and int(base, 16) >= 0


def test_ev_06_freeze_then_use_bundles_reproduces_identical_bundles(tmp_path: Path) -> None:
    store = BundleStore(tmp_path / "set1")
    texts = ["The first frozen claim text.", "The second frozen claim text."]
    originals = {}
    for i, text in enumerate(texts):
        bundle = make_bundle("c1", f"title {i}")
        BundleRecorder(store, f"g-{i}")(_claim(text), bundle)
        originals[bundle_key(text)] = bundle
    frozen = load_bundles(tmp_path / "set1")
    assert set(frozen) == set(originals)
    for key, bundle in originals.items():
        assert frozen[key].model_dump(mode="json") == bundle.model_dump(mode="json")
    # golden-id filter
    assert list(load_bundles(tmp_path / "set1", {"g-1"})) == [bundle_key(texts[1])]
    index = json.loads((tmp_path / "set1" / "bundles" / "index.json").read_text(encoding="utf-8"))
    assert index["golden"] == {"g-0": [bundle_key(texts[0])], "g-1": [bundle_key(texts[1])]}


def test_wp6_bundle_store_first_write_wins(tmp_path: Path) -> None:
    store = BundleStore(tmp_path)
    text = "A claim recorded on two runs."
    store.put("g", text, make_bundle("c1", "run one"))
    store.put("g", text, make_bundle("c1", "run two"))
    got = store.get(bundle_key(text))
    assert got is not None and got.sources[0].title == "run one"
    assert store.stats == {"writes": 1, "skipped_existing": 1}


def test_wp6_frozen_bundles_strict_miss_and_copy_semantics() -> None:
    key = bundle_key("present claim text here")
    frozen = FrozenBundles({key: make_bundle("c1", "original")})
    assert frozen.get(bundle_key("absent claim text")) is None
    assert frozen.misses == 1
    copy = frozen[key]
    copy.sources[0].title = "mutated"
    assert frozen[key].sources[0].title == "original"
    assert frozen.hits == 2
    assert frozen.has_text("present   claim text here")
    assert "nope" not in frozen and len(frozen) == 1


def test_wp6_load_bundles_missing_set_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_bundles(tmp_path / "nothing")


def _key_name(root: Path, kind: str, data: dict) -> str:
    try:
        from claimtrace_agent.search.snapshot import SnapshotStore
    except ImportError:  # WP2 absent: any file name is accepted (no key check)
        return "k1" if kind == "search" else "k2"
    store = SnapshotStore(root)
    key = (
        store.search_key(data["query"], data["max_results"])
        if kind == "search"
        else store.fetch_key(data["url"])
    )
    return key.rpartition("/")[2]


def test_wp6_snapshot_verify_counts_and_flags_problems(tmp_path: Path) -> None:
    root = tmp_path / "snap"
    (root / "search").mkdir(parents=True)
    (root / "fetch").mkdir()
    search = {"query": "Q  one", "max_results": 8, "backend": "serper", "hits": []}
    fetch = {"url": "https://example.org/a?utm_source=x", "status": "ok", "window": None}
    (root / "search" / f"{_key_name(root, 'search', search)}.json").write_text(
        json.dumps(search), encoding="utf-8"
    )
    (root / "fetch" / f"{_key_name(root, 'fetch', fetch)}.json").write_text(
        json.dumps(fetch), encoding="utf-8"
    )
    BundleStore(root).put("g", "A bundle claim text.", make_bundle("c1", "t"))
    report = verify_snapshot_set(root)
    assert report["ok"], report["problems"]
    assert report["search"] == 1 and report["fetch"] == 1 and report["bundles"] == 1

    (root / "search" / "bad.json").write_text("{not json", encoding="utf-8")
    (root / "fetch" / "partial.json").write_text(json.dumps({"url": "u"}), encoding="utf-8")
    bundle_file = next(p for p in (root / "bundles").glob("*.json") if p.name != "index.json")
    data = json.loads(bundle_file.read_text(encoding="utf-8"))
    data["claim_text"] = "tampered text"
    bundle_file.write_text(json.dumps(data), encoding="utf-8")
    report = verify_snapshot_set(root)
    assert not report["ok"]
    assert len(report["problems"]) == 3
    assert not verify_snapshot_set(tmp_path / "missing")["ok"]


def test_wp6_snapshot_verify_detects_renamed_level1_entry(tmp_path: Path) -> None:
    pytest.importorskip("claimtrace_agent.search.snapshot", reason="WP2 SnapshotStore not present")
    root = tmp_path / "snap"
    (root / "search").mkdir(parents=True)
    search = {"query": "q", "max_results": 8, "backend": "serper", "hits": []}
    (root / "search" / "0123abcd.json").write_text(json.dumps(search), encoding="utf-8")
    report = verify_snapshot_set(root)
    assert report["key_check"] and not report["ok"]
    assert "recomputed snapshot key" in report["problems"][0]


def test_wp6_frozen_bundles_accept_full_digest_keys() -> None:
    text = "A claim looked up by its full digest."
    frozen = FrozenBundles({bundle_key(text): make_bundle("c1", "t")})
    full = hashlib.sha256(normalize_for_match(text).encode("utf-8")).hexdigest()
    assert full in frozen and frozen.get(full) is not None
