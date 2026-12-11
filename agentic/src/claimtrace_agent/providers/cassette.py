"""CassetteProvider (DESIGN §5.8): exact LLM record/replay for eval regressions."""

import asyncio
import hashlib
import json
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Literal

from claimtrace_agent.models.llm import ChatRequest, ChatResponse
from claimtrace_agent.providers.base import (
    ChatProvider,
    ProviderCapabilities,
    ProviderError,
    ProviderErrorKind,
)
from claimtrace_agent.providers.scripted import default_scripted_capabilities


# DESIGN §5.8 — sha256 of canonical JSON of the request, excluding metadata.request_id
def cassette_key(request: ChatRequest) -> str:
    data: dict[str, Any] = request.model_dump(mode="json")
    data["metadata"].pop("request_id", None)
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class CassetteProvider:  # DESIGN §5.8
    name = "cassette"

    # DESIGN §5.8 — in replay mode `inner` may be None (model/capabilities come from the file)
    def __init__(self, inner: ChatProvider | None, path: Path, mode: Literal["record", "replay"]) -> None:
        if mode == "record" and inner is None:
            raise ValueError("CassetteProvider(mode='record') needs an inner provider")
        self.inner = inner
        self.path = Path(path)
        self.mode = mode
        self._lock = asyncio.Lock()
        self._entries: dict[str, deque[ChatResponse]] | None = None
        self.model = inner.model if inner is not None else "cassette"
        self.capabilities: ProviderCapabilities = (
            inner.capabilities if inner is not None else default_scripted_capabilities()
        )
        if mode == "replay":
            self._load()

    def _load(self) -> None:
        # DESIGN §5.8 — JSONL lines {key, response, model, capabilities}; same key → FIFO
        entries: dict[str, deque[ChatResponse]] = defaultdict(deque)
        header_seen = False
        if self.path.is_file():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                entries[row["key"]].append(ChatResponse.model_validate(row["response"]))
                if not header_seen and self.inner is None:
                    header_seen = True
                    self.model = str(row.get("model", self.model))
                    if row.get("capabilities"):
                        self.capabilities = ProviderCapabilities.model_validate(row["capabilities"])
        self._entries = entries

    # DESIGN §5.1 / §5.8
    async def complete(self, request: ChatRequest) -> ChatResponse:
        key = cassette_key(request)
        if self.mode == "replay":
            assert self._entries is not None  # noqa: S101 — loaded in __init__
            queue = self._entries.get(key)
            if not queue:
                raise ProviderError(
                    ProviderErrorKind.BAD_REQUEST, "cassette miss", provider=self.name, model=self.model
                )
            response = queue.popleft() if len(queue) > 1 else queue[0]
            return response.model_copy(deep=True)
        assert self.inner is not None  # noqa: S101 — enforced in __init__
        response = await self.inner.complete(request)
        row = {
            "key": key,
            "model": self.inner.model,
            "capabilities": self.inner.capabilities.model_dump(mode="json"),
            "response": response.model_dump(mode="json"),
        }
        async with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, sort_keys=True) + "\n")
        return response

    # DESIGN §5.1
    async def aclose(self) -> None:
        if self.inner is not None:
            await self.inner.aclose()
