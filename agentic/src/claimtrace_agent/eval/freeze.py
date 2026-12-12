"""Evidence-bundle freeze/replay (DESIGN §13.3 level 2) and snapshot-set verification.

Layout of a bundle set (`eval_data/snapshots/<NAME>/bundles/` by default):

    bundles/<bundle_key>.json   {"key", "golden_id", "claim_text", "bundle": EvidenceBundle}
    bundles/index.json          {"version": 1, "golden": {golden_id: [bundle_key, ...]}}

`bundle_key = sha256(normalize_for_match(claim.text))[:16]` (DESIGN §13.3), computed from the
EXTRACTED claim text, because that is what `run_verification(frozen_bundles=...)` looks up.
"""

import hashlib
import importlib
import json
import os
import tempfile
import threading
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

from claimtrace_agent.eval.golden import normalize_for_match
from claimtrace_agent.models.domain import Claim, EvidenceBundle

BUNDLES_DIRNAME = "bundles"
BUNDLE_KEY_CHARS = 16
INDEX_FILENAME = "index.json"


# DESIGN §13.3 — bundle key of a claim text
def bundle_key(claim_text: str) -> str:
    return hashlib.sha256(normalize_for_match(claim_text).encode("utf-8")).hexdigest()[:BUNDLE_KEY_CHARS]


# DESIGN §13.3 — accept the full sha256 hex digest too (a lookup by an un-truncated digest of the same
# text maps to the same 16-char key; see docs/amendments/WP6.md A-2)
def canonical_bundle_key(key: str) -> str:
    return key[:BUNDLE_KEY_CHARS] if len(key) == 64 else key


# DESIGN §13.3 — atomic write: tmp file + os.replace
def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class BundleStore:  # DESIGN §13.3 level 2
    """On-disk bundle set. Writes are first-write-wins per key (a freeze run with N > 1 keeps the
    bundle from the first run that produced it)."""

    # DESIGN §13.3
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.dir = self.root / BUNDLES_DIRNAME
        self._lock = threading.Lock()
        self.stats: dict[str, int] = {"writes": 0, "skipped_existing": 0}

    def _index(self) -> dict[str, list[str]]:
        path = self.dir / INDEX_FILENAME
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        golden = data.get("golden", {})
        return {str(k): [str(x) for x in v] for k, v in golden.items()}

    # DESIGN §13.3 — record one bundle for a golden claim
    def put(self, golden_id: str, claim_text: str, bundle: EvidenceBundle) -> str:
        key = bundle_key(claim_text)
        with self._lock:
            path = self.dir / f"{key}.json"
            if path.is_file():
                self.stats["skipped_existing"] += 1
            else:
                atomic_write_json(
                    path,
                    {
                        "key": key,
                        "golden_id": golden_id,
                        "claim_text": claim_text,
                        "bundle": bundle.model_dump(mode="json"),
                    },
                )
                self.stats["writes"] += 1
            index = self._index()
            keys = index.setdefault(golden_id, [])
            if key not in keys:
                keys.append(key)
                atomic_write_json(self.dir / INDEX_FILENAME, {"version": 1, "golden": index})
        return key

    # DESIGN §13.3
    def get(self, key: str) -> EvidenceBundle | None:
        path = self.dir / f"{key}.json"
        if not path.is_file():
            return None
        return EvidenceBundle.model_validate(json.loads(path.read_text(encoding="utf-8"))["bundle"])

    # DESIGN §13.3 — every bundle in the set, keyed by bundle key (optionally only some golden ids)
    def load_all(self, golden_ids: set[str] | None = None) -> dict[str, EvidenceBundle]:
        out: dict[str, EvidenceBundle] = {}
        if not self.dir.is_dir():
            return out
        for path in sorted(self.dir.glob("*.json")):
            if path.name == INDEX_FILENAME:
                continue
            row = json.loads(path.read_text(encoding="utf-8"))
            if golden_ids is not None and row.get("golden_id") not in golden_ids:
                continue
            out[str(row["key"])] = EvidenceBundle.model_validate(row["bundle"])
        return out

    # DESIGN §13.4 `snapshot verify` — JSON validity + key consistency
    def verify(self) -> dict[str, Any]:
        problems: list[str] = []
        count = 0
        if self.dir.is_dir():
            for path in sorted(self.dir.glob("*.json")):
                if path.name == INDEX_FILENAME:
                    continue
                count += 1
                try:
                    row = json.loads(path.read_text(encoding="utf-8"))
                    EvidenceBundle.model_validate(row["bundle"])
                except (ValueError, KeyError, TypeError) as exc:
                    problems.append(f"{path.name}: invalid ({type(exc).__name__})")
                    continue
                if row.get("key") != path.stem or bundle_key(str(row.get("claim_text", ""))) != path.stem:
                    problems.append(f"{path.name}: key does not match bundle_key(claim_text)")
        return {"bundles": count, "golden_ids": len(self._index()), "problems": problems}


class BundleRecorder:  # DESIGN §13.3 level 2 — sink handed to run_verification(bundle_sink=...)
    """Callable `(claim, bundle) -> None` bound to one golden id."""

    # DESIGN §13.3
    def __init__(self, store: BundleStore, golden_id: str) -> None:
        self.store = store
        self.golden_id = golden_id
        self.keys: list[str] = []

    def __call__(self, claim: Claim, bundle: EvidenceBundle) -> None:
        self.keys.append(self.store.put(self.golden_id, claim.text, bundle))


class FrozenBundles(Mapping[str, EvidenceBundle]):  # DESIGN §13.3 level 2
    """Read-only mapping passed as `frozen_bundles`; counts lookups so misses are reportable.

    Returns deep copies so the pipeline can never mutate the frozen set between claims/runs."""

    # DESIGN §13.3
    def __init__(self, bundles: Mapping[str, EvidenceBundle]) -> None:
        self._bundles = dict(bundles)
        self.hits = 0
        self.misses = 0

    def __getitem__(self, key: str) -> EvidenceBundle:
        bundle = self._bundles.get(canonical_bundle_key(key))
        if bundle is None:
            self.misses += 1
            raise KeyError(key)
        self.hits += 1
        return bundle.model_copy(deep=True)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and canonical_bundle_key(key) in self._bundles

    def __iter__(self) -> Iterator[str]:
        return iter(self._bundles)

    def __len__(self) -> int:
        return len(self._bundles)

    # DESIGN §13.3 — whether an extracted claim text has a frozen bundle (no counter change)
    def has_text(self, claim_text: str) -> bool:
        return bundle_key(claim_text) in self._bundles


# DESIGN §13.3 — `--use-bundles NAME`
def load_bundles(root: Path, golden_ids: set[str] | None = None) -> FrozenBundles:
    store = BundleStore(root)
    if not store.dir.is_dir():
        raise FileNotFoundError(f"no bundle set at {store.dir}")
    return FrozenBundles(store.load_all(golden_ids))


# DESIGN §13.3 — `--freeze-bundles NAME`
def freeze_bundles(root: Path) -> BundleStore:
    return BundleStore(root)


def _level1_key_fn(root: Path) -> Callable[[str, dict[str, Any]], str | None] | None:
    # DESIGN §13.3 — recompute WP2 SnapshotStore keys when WP2 is present (dynamic: WP6 must not
    # require WP2 to import)
    try:
        module = importlib.import_module("claimtrace_agent.search.snapshot")
        store = module.SnapshotStore(root)
    except (ImportError, AttributeError, TypeError, OSError):
        return None

    def key_for(kind: str, data: dict[str, Any]) -> str | None:
        try:
            if kind == "search":
                key = str(store.search_key(str(data["query"]), int(data["max_results"])))
            else:
                key = str(store.fetch_key(str(data["url"])))
        except (KeyError, TypeError, ValueError):
            return None
        return key.rpartition("/")[2]

    return key_for


# DESIGN §13.4 `snapshot verify NAME` — level-1 (search/fetch) entries + level-2 bundles
def verify_snapshot_set(root: Path) -> dict[str, Any]:
    root = Path(root)
    report: dict[str, Any] = {"root": str(root), "exists": root.is_dir()}
    problems: list[str] = []
    key_for = _level1_key_fn(root)
    report["key_check"] = key_for is not None
    required = {"search": ("query", "max_results", "hits"), "fetch": ("url", "status")}
    for kind, keys in required.items():
        count = 0
        folder = root / kind
        if folder.is_dir():
            for path in sorted(folder.glob("*.json")):
                count += 1
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except ValueError:
                    problems.append(f"{kind}/{path.name}: invalid JSON")
                    continue
                if not isinstance(data, dict) or any(k not in data for k in keys):
                    problems.append(f"{kind}/{path.name}: missing one of {list(keys)}")
                    continue
                if key_for is not None and key_for(kind, data) != path.stem:
                    problems.append(f"{kind}/{path.name}: file name is not the recomputed snapshot key")
        report[kind] = count
    bundle_report = BundleStore(root).verify()
    report["bundles"] = bundle_report["bundles"]
    report["bundle_golden_ids"] = bundle_report["golden_ids"]
    problems.extend(f"bundles/{p}" for p in bundle_report["problems"])
    report["problems"] = problems
    report["ok"] = report["exists"] and not problems
    return report
