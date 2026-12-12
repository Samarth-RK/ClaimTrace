"""SnapshotStore (DESIGN §13.3 level 1): record/replay of search responses and fetched windows.

Layout: `<root>/search/<key>.json` = {query, max_results, backend, hits: [SearchHit…]} and
`<root>/fetch/<key>.json` = {url, status, window}. Writes are atomic (tmp file + os.replace).
"""

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from claimtrace_agent.deterministic.text import normalize_for_match
from claimtrace_agent.deterministic.urls import canonicalize_url

KEY_CHARS = 32


class SnapshotStore:  # DESIGN §13.3
    # DESIGN §13.3 — root = SNAPSHOT_DIR/<SNAPSHOT_SET>
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.stats: dict[str, int] = {"hits": 0, "misses": 0, "writes": 0}

    # DESIGN §13.3 — sha256(f"search|{normalize_for_match(query)}|{max_results}")[:32]
    def search_key(self, query: str, max_results: int) -> str:
        raw = f"search|{normalize_for_match(query)}|{max_results}"
        return "search/" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:KEY_CHARS]

    # DESIGN §13.3 — sha256(f"fetch|{canonicalize_url(url)}")[:32]
    def fetch_key(self, url: str) -> str:
        raw = f"fetch|{canonicalize_url(url)}"
        return "fetch/" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:KEY_CHARS]

    def _path(self, key: str) -> Path:
        # Keys are "<kind>/<hex>"; anything else is rejected so a key can never escape root.
        kind, _, digest = key.partition("/")
        if kind not in {"search", "fetch"} or not digest.isalnum():
            raise ValueError("invalid snapshot key")
        return self.root / kind / f"{digest}.json"

    # DESIGN §13.3 — counts hits and misses; unreadable entries count as misses.
    def get(self, key: str) -> dict[str, Any] | None:
        path = self._path(key)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.stats["misses"] += 1
            return None
        if not isinstance(data, dict):
            self.stats["misses"] += 1
            return None
        self.stats["hits"] += 1
        return data

    # DESIGN §13.3 — atomic write: tmp file in the same directory + os.replace.
    def put(self, key: str, value: dict[str, Any]) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(value, fh, ensure_ascii=False, sort_keys=True, indent=1)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        self.stats["writes"] += 1
