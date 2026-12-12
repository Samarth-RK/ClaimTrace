"""E2E-01..04 (DESIGN §18.7): the offline demo profile through the real service and pipeline.

No mocks inside the system: `create_app(settings)` builds the default deps (provider registry →
DemoScriptedProvider from `eval_data/demo/script.json`, SearchService + PageFetcher replaying
`eval_data/snapshots/demo`). Only the transport is in-process (httpx ASGITransport).
LOG-01 is re-run here against this real pipeline (BUILD_PLAN WP7).
"""

import json
import logging
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from claimtrace_agent.config import Settings
from claimtrace_agent.models.common import Verdict
from claimtrace_agent.models.domain import ClaimVerdict, VerificationResult
from claimtrace_agent.models.trace import TraceEvent, TraceEventType
from claimtrace_agent.service.app import create_app

pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parents[3]
DEMO = ROOT / "eval_data" / "demo"
SNAPSHOTS = ROOT / "eval_data" / "snapshots"
WP5_STREAM = ROOT / "extension" / "tests" / "fixtures" / "trace_stream.json"
ORIGIN = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
SOURCE_URL = "https://news.example.com/2026/energy-claims?utm_source=feed"

TEXTS = {t["name"]: t for t in json.loads((DEMO / "demo_texts.json").read_text(encoding="utf-8"))}
GOLDEN = json.loads((DEMO / "golden_demo.json").read_text(encoding="utf-8"))
FIVE = TEXTS["five-verdicts"]
LAKE = TEXTS["auto-reresearch"]


def demo_overrides() -> dict[str, Any]:
    # DESIGN §15.2 — the offline demo profile (as documented in .env.example), absolute paths
    return {
        "env": "dev",
        "llm_provider_fast": "scripted",
        "llm_provider_smart": "scripted",
        "scripted_fixture_path": DEMO / "script.json",
        "snapshot_mode": "replay",
        "snapshot_set": "demo",
        "snapshot_dir": SNAPSHOTS,
        "allowed_extension_origin": ORIGIN,
        "rate_limit_per_hour": 1000,
    }


@pytest.fixture
def demo_settings(settings_factory: Callable[..., Settings]) -> Callable[..., Settings]:
    def make(**overrides: Any) -> Settings:
        return settings_factory(**(demo_overrides() | overrides))

    return make


@asynccontextmanager
async def demo_client(settings: Settings) -> AsyncIterator[tuple[FastAPI, httpx.AsyncClient]]:
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, client=("203.0.113.77", 50000))
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver", headers={"Origin": ORIGIN}, timeout=60
        ) as client:
            yield app, client


def body(text: str) -> dict[str, Any]:
    return {"highlighted_text": text, "source_url": SOURCE_URL}


def parse_sse(raw: str) -> list[tuple[str, str | None, Any]]:
    """[(event, id, parsed data)] — pings (comment frames) are skipped."""
    frames: list[tuple[str, str | None, Any]] = []
    for block in raw.replace("\r\n", "\n").split("\n\n"):
        lines = [ln for ln in block.split("\n") if ln and not ln.startswith(":")]
        if not lines:
            continue
        event, fid, data = "message", None, []
        for ln in lines:
            key, _, value = ln.partition(":")
            value = value[1:] if value.startswith(" ") else value
            if key == "event":
                event = value
            elif key == "id":
                fid = value
            elif key == "data":
                data.append(value)
        frames.append((event, fid, json.loads("\n".join(data))))
    return frames


def assert_wire_complete(result: dict[str, Any]) -> None:
    # WP5 Q1 — every model field is on the wire (no exclude_none / exclude_defaults)
    assert set(result) == set(VerificationResult.model_fields)
    for v in result["verdicts"]:
        assert set(v) == set(ClaimVerdict.model_fields)


def check_five(result: dict[str, Any]) -> VerificationResult:
    assert_wire_complete(result)
    res = VerificationResult.model_validate(result)
    assert res.claims_processed == 5 and res.schema_version == "agentic-1"
    by_id = {v.claim_id: v for v in res.verdicts}
    assert {cid: v.verdict.value for cid, v in by_id.items()} == FIVE["expected"]
    assert {v.verdict for v in res.verdicts} == set(Verdict)  # all five verdicts
    for v in res.verdicts:
        assert v.error_flag is None
        assert v.rule_agrees is True  # judge and advisory agree on the demo evidence
        assert 1 <= len(v.sources) <= 5
        assert v.reasoning_chain.step_verdict
    # MISLEADING_CONTEXT carries literal vs implied (amendment wp7.5)
    mis = by_id["c2"]
    assert mis.literal_core == "Country Z has the largest solar capacity in its region"
    assert mis.implied_conclusion == "Country Z's electricity grid is the cleanest in its region"
    assert mis.missing_context and mis.context_gap and mis.context and mis.context.grounded
    # intra-claim conflict + judge-requested re-research
    dis = by_id["c4"]
    assert dis.research_rounds == 2
    assert dis.intra_conflict is not None and dis.intra_conflict.intra_conflict
    assert dis.intra_conflict.conflict_pairs and dis.intra_conflict.leaning == "genuinely_split"
    assert any(q.round == 2 and q.issued_by == "researcher" for q in dis.queries)
    # cross-claim conflict
    assert [(p.claim_a_id, p.claim_b_id) for p in res.inter_claim_conflicts] == [("c1", "c2")]
    assert by_id["c1"].metrics is not None and by_id["c1"].metrics.max_cross_conflict_severity > 0
    # a failed page fetch is a visible, non-fatal degradation
    assert by_id["c3"].degradations == ["fetch_partial"]
    assert all(v.degradations == [] for cid, v in by_id.items() if cid != "c3")
    # trace summary: 29 scripted LLM calls (one analyst self-correction), $0 scripted model
    assert res.trace.llm_calls == 29 and res.trace.tool_calls > 20
    assert res.trace.estimated_cost_usd == 0.0
    assert {r.agent.value for r in res.trace.agent_runs} >= {
        "claim_extractor",
        "researcher",
        "evidence_analyst",
        "conflict_auditor",
        "cross_claim_auditor",
        "verdict_judge",
    }
    return res


# ---------------------------------------------------------------- E2E-01 (JSON)


async def test_e2e_01_verify_json_five_verdicts(demo_settings: Callable[..., Settings]) -> None:
    async with demo_client(demo_settings()) as (_app, c):
        health = await c.get("/health")
        ready = await c.get("/ready")
        resp = await c.post("/api/verify", json=body(FIVE["text"]))
        again = await c.post("/api/verify", json=body(FIVE["text"]))
    assert health.status_code == 200 and ready.status_code == 200, ready.text
    assert ready.json()["status"] == "ready"
    assert resp.status_code == 200, resp.text
    assert resp.headers["x-request-id"] == resp.json()["request_id"]
    first = check_five(resp.json())
    assert first.cache_hit is False
    cached = again.json()
    assert again.status_code == 200 and cached["cache_hit"] is True
    assert [v["verdict"] for v in cached["verdicts"]] == [v.verdict.value for v in first.verdicts]


async def test_e2e_01_auto_reresearch_then_fast_path(demo_settings: Callable[..., Settings]) -> None:
    async with demo_client(demo_settings()) as (_app, c):
        resp = await c.post("/api/verify", json=body(LAKE["text"]))
    assert resp.status_code == 200, resp.text
    (v,) = VerificationResult.model_validate(resp.json()).verdicts
    assert v.verdict == Verdict.UNVERIFIABLE and v.verdict_basis == "insufficient_evidence"
    assert v.research_rounds == 2 and v.confidence_source == "deterministic"
    assert v.advisory_verdict == Verdict.UNVERIFIABLE


@pytest.mark.parametrize("row", GOLDEN, ids=[g["id"] for g in GOLDEN])
async def test_e2e_01_single_claim_demo_texts(
    row: dict[str, Any], demo_settings: Callable[..., Settings]
) -> None:
    async with demo_client(demo_settings()) as (_app, c):
        resp = await c.post("/api/verify", json=body(row["claim_text"]))
    assert resp.status_code == 200, resp.text
    (v,) = resp.json()["verdicts"]
    assert v["verdict"] == row["expected_verdict"]


async def test_e2e_01_unknown_text_is_no_claims(demo_settings: Callable[..., Settings]) -> None:
    async with demo_client(demo_settings()) as (_app, c):
        resp = await c.post("/api/verify", json=body("This sentence is not part of any offline demo script."))
        stream = await c.post(
            "/api/verify/stream", json=body("Another sentence that the offline demo does not know about.")
        )
    assert resp.status_code == 422 and resp.json()["error"] == "no_claims"
    frames = parse_sse(stream.text)
    assert frames[-1][0] == "error" and frames[-1][2]["error"] == "no_claims"


# ---------------------------------------------------------------- E2E-02 (SSE)


def _tokens_limit_for_final_call_warning(result: VerificationResult) -> int:
    # Pick MAX_TOKENS_PER_REQUEST so the 0.85 warn fraction is crossed only by the last LLM call
    # (the round-2 judge of c4): total/limit = 0.86 while (total - last call)/limit < 0.85.
    total = result.trace.usage.input_tokens + result.trace.usage.output_tokens
    return int(total / 0.86)


async def test_e2e_02_stream_events_and_order(demo_settings: Callable[..., Settings]) -> None:
    async with demo_client(demo_settings()) as (_app, c):
        measured = VerificationResult.model_validate(
            (await c.post("/api/verify", json=body(FIVE["text"]))).json()
        )
    settings = demo_settings(max_tokens_per_request=_tokens_limit_for_final_call_warning(measured))
    async with demo_client(settings) as (_app, c):
        resp = await c.post("/api/verify/stream", json=body(FIVE["text"]))
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-cache" and resp.headers["x-accel-buffering"] == "no"
    frames = parse_sse(resp.text)
    kinds = [f[0] for f in frames]
    assert kinds.count("result") == 1 and kinds[-1] == "result" and "error" not in kinds
    assert set(kinds[:-1]) == {"trace"}
    events = [TraceEvent.model_validate(data) for kind, _id, data in frames if kind == "trace"]
    ids = [int(fid) for kind, fid, _ in frames if kind == "trace" and fid is not None]
    assert ids == [e.seq for e in events]
    assert [e.seq for e in events] == sorted({e.seq for e in events})  # strictly increasing
    assert all(e.visibility == "public" for e in events)
    assert {e.request_id for e in events} == {resp.headers["x-request-id"]}
    types = [e.type for e in events]
    # AUDIT-COR-M-2 — every start has an end
    from collections import Counter

    started = Counter((e.agent, e.claim_id) for e in events if e.type == TraceEventType.AGENT_STARTED)
    finished = Counter((e.agent, e.claim_id) for e in events if e.type == TraceEventType.AGENT_FINISHED)
    assert started == finished
    calls = {e.data["call_id"] for e in events if e.type == TraceEventType.TOOL_CALL}
    assert calls <= {e.data["call_id"] for e in events if e.type == TraceEventType.TOOL_RESULT}
    assert types[0] == TraceEventType.RUN_STARTED and types[-1] == TraceEventType.RUN_FINISHED
    first_research_call = next(
        i for i, e in enumerate(events) if e.type == TraceEventType.TOOL_CALL and e.claim_id is not None
    )
    assert types.index(TraceEventType.CLAIMS_EXTRACTED) < first_research_call
    verdict_idx = [i for i, t in enumerate(types) if t == TraceEventType.CLAIM_VERDICT]
    assert len(verdict_idx) == 5 and verdict_idx[-1] < len(types) - 1
    # every tool_result answers an earlier tool_call; agents start before they finish
    called: set[str] = set()
    open_agents: dict[tuple[str | None, str | None], int] = {}
    for e in events:
        if e.type == TraceEventType.TOOL_CALL:
            called.add(e.data["call_id"])
        elif e.type == TraceEventType.TOOL_RESULT:
            assert e.data["call_id"] in called
        elif e.type == TraceEventType.AGENT_STARTED:
            key = (e.agent.value if e.agent else None, e.claim_id)
            open_agents[key] = open_agents.get(key, 0) + 1
        elif e.type == TraceEventType.AGENT_FINISHED:
            key = (e.agent.value if e.agent else None, e.claim_id)
            assert open_agents.get(key, 0) > 0
            open_agents[key] -= 1
    assert all(n == 0 for n in open_agents.values())
    # the demo shows: self-correction, re-research, a fetch degradation, domain-labelled fetches
    research = [e for e in events if e.type == TraceEventType.RESEARCH_REQUESTED]
    assert [(e.claim_id, e.data["target"], e.data["granted"]) for e in research] == [("c4", "recency", True)]
    assert any(e.type == TraceEventType.VALIDATION_ERROR and e.claim_id == "c1" for e in events)
    assert any(e.type == TraceEventType.DEGRADATION and e.data["flag"] == "fetch_partial" for e in events)
    agent_fetches = [
        e
        for e in events
        if e.type == TraceEventType.TOOL_CALL
        and e.data["tool"] == "fetch_page"
        and not e.data["call_id"].startswith("prefetch-")
    ]
    assert agent_fetches and all(e.data["args_preview"].get("domain") for e in agent_fetches)  # WP5 Q4
    warnings = [e for e in events if e.type == TraceEventType.BUDGET_WARNING]
    assert [w.data["dimension"] for w in warnings] == ["tokens"]
    # the result frame is the same VerificationResult contract as /api/verify
    result = check_five(frames[-1][2])
    assert result.request_id == resp.headers["x-request-id"]
    # WP5's hand-written fixture: every event validates, and no event type in it is absent here
    fixture = json.loads(WP5_STREAM.read_text(encoding="utf-8"))
    fixture_events = [TraceEvent.model_validate(e) for e in fixture]
    missing = {e.type for e in fixture_events} - set(types)
    assert not missing, f"fixture event types absent from the real stream: {sorted(missing)}"


async def test_e2e_02_stream_cache_hit(demo_settings: Callable[..., Settings]) -> None:
    async with demo_client(demo_settings()) as (_app, c):
        await c.post("/api/verify", json=body(LAKE["text"]))
        resp = await c.post("/api/verify/stream", json=body(LAKE["text"]))
    frames = parse_sse(resp.text)
    assert [f[0] for f in frames] == ["trace", "result"]
    assert frames[0][2]["type"] == "cache_hit" and frames[1][2]["cache_hit"] is True


# ---------------------------------------------------------------- LOG-01 (real pipeline)


async def test_log_01_real_pipeline_never_logs_user_content(
    demo_settings: Callable[..., Settings],
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(logging.DEBUG)
    script = json.loads((DEMO / "script.json").read_text(encoding="utf-8"))
    five = next(d for d in script["demos"] if d["name"] == "five-verdicts")
    forbidden: set[str] = {
        FIVE["text"],
        LAKE["text"],
        "203.0.113.77",
        "/2026/energy-claims",
        "utm_source=feed",
    }
    for step in five["steps"]:
        for call in (step.get("response") or {}).get("tool_calls", []):
            args = call["arguments"]
            forbidden.update(c["text"] for c in args.get("claims", []))
            if "query" in args:
                forbidden.add(args["query"])
            forbidden.update(a["evidence_quote"] for a in args.get("assessments", []) if a["evidence_quote"])
            if args.get("reasoning"):
                forbidden.add(args["reasoning"][:60])
    for snap in (SNAPSHOTS / "demo" / "fetch").glob("*.json"):
        data = json.loads(snap.read_text(encoding="utf-8"))
        forbidden.add(data["url"].split("/", 3)[3])  # the path part of each page URL
        if data["window"]:
            forbidden.add(data["window"][:80])
    async with demo_client(demo_settings()) as (_app, c):
        await c.post("/api/verify", json=body(FIVE["text"]))
        await c.post("/api/verify/stream", json=body(LAKE["text"]))
        await c.post("/api/verify", json=body("Text the demo does not know, which ends as no_claims."))
    records = []
    for r in caplog.records:
        records.append(r.getMessage())
        records.extend(
            repr(v)
            for k, v in vars(r).items()
            if k not in logging.LogRecord("", 0, "", 0, "", None, None).__dict__
        )
    records.append(capsys.readouterr().out)
    assert any("request_received" in t for t in records)
    for text in records:
        for needle in forbidden:
            assert needle.lower() not in text.lower(), f"{needle[:60]!r} leaked into a log line"


# ---------------------------------------------------------------- E2E-03 / E2E-04 (subprocess)


def _clean_env(**extra: str) -> dict[str, str]:
    env = {
        k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_TOKEN")) and k != "GROQ_API_KEY"
    }
    env.update(extra)
    return env


def test_e2e_03_eval_cli_on_demo_set_in_replay(tmp_path: Path) -> None:
    env = _clean_env(
        LLM_PROVIDER_FAST="scripted",
        LLM_PROVIDER_SMART="scripted",
        SCRIPTED_FIXTURE_PATH=str(DEMO / "script.json"),
        SNAPSHOT_MODE="replay",
        SNAPSHOT_SET="demo",
        SNAPSHOT_DIR=str(SNAPSHOTS),
    )
    proc = subprocess.run(  # noqa: S603 — fixed argv
        [
            sys.executable,
            "-m",
            "claimtrace_agent.eval",
            "run",
            "--set",
            str(DEMO / "golden_demo.json"),
            "--runs",
            "1",
            "--snapshot",
            "replay",
            "--snapshot-set",
            "demo",
            "--out",
            str(tmp_path / "runs"),
            "--label",
            "e2e",
        ],
        cwd=tmp_path,  # no stray .env is read
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    (run_dir,) = [p for p in (tmp_path / "runs").iterdir() if p.is_dir()]
    rows = [json.loads(line) for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == len(GOLDEN)
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    assert "100.0%" in (run_dir / "report.md").read_text(encoding="utf-8")
    assert report


def test_e2e_04_lint_imports() -> None:
    exe = Path(sys.executable).with_name("lint-imports" + (".exe" if os.name == "nt" else ""))
    argv = [str(exe)] if exe.exists() else [sys.executable, "-m", "importlinter.cli"]
    proc = subprocess.run(  # noqa: S603 — fixed argv
        [*argv, "--config", str(ROOT / ".importlinter")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-2000:]
    assert "0 broken" in proc.stdout
