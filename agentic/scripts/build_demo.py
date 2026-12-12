"""Build the offline demo (DESIGN §15.2 "offline demo" profile, §18.7; amendment wp7.7).

Writes, from the scenario tables below:
- `eval_data/demo/script.json`   — DemoScriptedProvider script (every agent turn, per demo text)
- `eval_data/demo/demo_texts.json` — the demo texts with their expected verdicts
- `eval_data/demo/golden_demo.json` — a 5-row golden set (single-claim texts) for the eval CLI
- `eval_data/snapshots/demo/{search,fetch}/*.json` — level-1 snapshots for every query/page

Everything is invented (Country Z, vitamin Q, Lake Q) and every domain is under the reserved
`example.*` names, so nothing imitates a real outlet. Ledger IDs and snapshot keys are computed
with the production functions (seed templates, SnapshotStore keys, canonical URLs), so the script
cannot drift from the pipeline. Re-run after changing a scenario:

    .venv/Scripts/python scripts/build_demo.py      (from agentic/)
"""

import json
import shutil
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from claimtrace_agent.config import Settings  # noqa: E402
from claimtrace_agent.deterministic.urls import canonicalize_url  # noqa: E402
from claimtrace_agent.eval.golden import assign_splits  # noqa: E402
from claimtrace_agent.models.common import AgentName, ClaimType, SearchBackendName  # noqa: E402
from claimtrace_agent.models.domain import Claim  # noqa: E402
from claimtrace_agent.models.llm import Usage  # noqa: E402
from claimtrace_agent.providers.scripted import (  # noqa: E402
    DEMO_FORMAT,
    ScriptStep,
    multi_tool_response,
    tool_call_response,
)
from claimtrace_agent.search.snapshot import SnapshotStore  # noqa: E402
from claimtrace_agent.tools.research import seed_queries  # noqa: E402

DEMO_DIR = ROOT / "eval_data" / "demo"
SNAP_DIR = ROOT / "eval_data" / "snapshots" / "demo"
MAX_RESULTS = Settings(_env_file=None).search_results_per_query  # type: ignore[call-arg]
AGENT_MAX_RESULTS = 8  # web_search tool default

# Plausible per-call token usage, so the trace panel and cost/usage counters look realistic
# (the scripted model is priced at $0).
USAGE: dict[AgentName, Usage] = {
    AgentName.CLAIM_EXTRACTOR: Usage(input_tokens=900, output_tokens=260),
    AgentName.RESEARCHER: Usage(input_tokens=1400, output_tokens=120),
    AgentName.EVIDENCE_ANALYST: Usage(input_tokens=2600, output_tokens=480),
    AgentName.CONFLICT_AUDITOR: Usage(input_tokens=1800, output_tokens=260),
    AgentName.CROSS_CLAIM_AUDITOR: Usage(input_tokens=2100, output_tokens=150),
    AgentName.VERDICT_JUDGE: Usage(input_tokens=2400, output_tokens=320),
}


# ---- scenario model ----------------------------------------------------------------------------


@dataclass
class Src:
    key: str
    domain: str
    path: str
    title: str
    sentence: str  # appears in the snippet and the fetched window; analyst quotes come from it
    published: str | None = "2026-10-15"
    fetch: str = "ok"  # ok | not_useful | failed

    @property
    def url(self) -> str:
        return f"https://{self.domain}/{self.path}"

    def snippet(self) -> str:
        return self.sentence

    def window(self) -> str:
        return (
            f"{self.title}. {self.sentence} The figures were published with the full methodology and "
            "a table of annual values; the agency notes that revisions are possible when late data arrive."
        )


@dataclass
class Assess:
    stance: str
    core: str | None = None
    relevance: float = 8.0
    rationale: str = "addresses the claim directly"
    quote: bool = True


@dataclass
class Round:
    searches: list[tuple[str, str, list[Src]]]  # (query, purpose, hits) issued by the researcher
    fetch_keys: list[str]  # researcher fetch_page calls (by source key)
    select: list[str]  # selected source keys
    counter_found: bool
    notes: str
    assess: dict[str, Assess]
    context: dict[str, Any] | None = None  # analyst context (keys → resolved ids)
    analyst_first_bad_quote: str | None = None  # key whose first quote is paraphrased (rejected once)
    conflict: dict[str, Any] | None = None  # conflict-auditor submission (keys → ids)


@dataclass
class ClaimScenario:
    text: str
    type: ClaimType
    span: str
    literal_core: str
    implied: str | None
    hint: str
    seeds: list[list[Src]]  # hits for the 3 seed templates (direct, official, counter)
    rounds: list[Round]
    judge: list[dict[str, Any]] = field(default_factory=list)  # judge turns (keys → ids), in order
    expected: str = ""
    # filled by build()
    ids: dict[str, str] = field(default_factory=dict)


# ---- scenarios ---------------------------------------------------------------------------------

G1 = "stats.example.gov"
G2 = "energy.example.gov"
G3 = "health.example.gov"
E1 = "research.example.edu"
E2 = "journal.example.ac.uk"
I1 = "agency.example.int"
N1 = "news.example.com"
B1 = "blog.example.net"


def wind() -> ClaimScenario:
    text = "Country Z generated 41 percent of its electricity from wind power in 2025."
    s1 = Src(
        "grid",
        G2,
        "wind-2025",
        "Electricity generation by source, 2025",
        "Wind turbines generated 41 percent of Country Z's electricity in 2025, the energy ministry reported.",
    )
    s2 = Src(
        "stats",
        G1,
        "energy-balance",
        "Annual energy balance",
        "Wind power supplied 41 percent of national electricity generation in 2025.",
    )
    s3 = Src(
        "iea",
        I1,
        "country-z-review",
        "Country Z energy policy review",
        "In 2025 wind accounted for 41 percent of electricity generated in Country Z.",
    )
    s4 = Src(
        "critic",
        E1,
        "wind-curtailment",
        "Wind curtailment in Country Z",
        "Curtailment reduced wind output in some months, but the annual share still reached 41 percent.",
    )
    s5 = Src(
        "capshare",
        E2,
        "capacity-factors",
        "Capacity factors in northern grids",
        "Shares of generation differ from shares of installed capacity, which for wind was 33 percent.",
    )
    return ClaimScenario(
        text=text,
        type=ClaimType.ECONOMIC,
        span="generated 41 percent of its electricity from wind power",
        literal_core=text.rstrip("."),
        implied=None,
        hint="checkable",
        seeds=[[s1, s2], [s3], [s4]],
        rounds=[
            Round(
                searches=[("Country Z wind share of generation vs installed capacity", "context", [s5])],
                fetch_keys=["grid"],
                select=["grid", "stats", "iea", "critic", "capshare"],
                counter_found=False,
                notes="Direct, official and counter searches all report 41 percent for 2025; a context "
                "search separated generation share from capacity share.",
                assess={
                    "grid": Assess("SUPPORTING", relevance=9.5),
                    "stats": Assess("SUPPORTING", relevance=9.0),
                    "iea": Assess("SUPPORTING", relevance=8.5),
                    "critic": Assess(
                        "SUPPORTING", relevance=7.0, rationale="qualifies months, confirms the annual share"
                    ),
                    "capshare": Assess(
                        "NEUTRAL", relevance=5.0, rationale="about capacity, not generation", quote=False
                    ),
                },
                context={"present": False},
                analyst_first_bad_quote="stats",
            )
        ],
        judge=[
            {
                "verdict": "VERIFIED",
                "verdict_basis": "evidence_supports",
                "checkability": "checkable",
                "confidence": 0.88,
                "reasoning": "The energy ministry [grid], the statistics office [stats] and an international "
                "review [iea] independently report that wind supplied 41 percent of 2025 generation.",
                "missing_context": None,
                "key_source_ids": ["grid", "stats", "iea"],
            }
        ],
        expected="VERIFIED",
    )


def solar() -> ClaimScenario:
    text = "Country Z has the largest solar capacity in its region, which proves its grid is the cleanest."
    s1 = Src(
        "solar",
        G2,
        "solar-capacity",
        "Installed solar capacity by country",
        "Country Z has the largest installed solar capacity in the region at 48 gigawatts.",
    )
    s2 = Src(
        "ranking",
        E1,
        "regional-solar",
        "Regional solar rankings",
        "Country Z leads the region in solar capacity, ahead of its two neighbours.",
    )
    s3 = Src(
        "intensity",
        I1,
        "grid-intensity",
        "Grid carbon intensity in the region",
        "Country Z still generates most of its electricity from coal, so its grid carbon intensity is above the regional average.",
    )
    s4 = Src(
        "caveat",
        E2,
        "capacity-vs-emissions",
        "Capacity is not emissions",
        "A large solar fleet does not by itself make a grid clean; the fuel mix of the remaining generation matters.",
    )
    s5 = Src(
        "wind41",
        N1,
        "wind-record",
        "Wind record year",
        "Commentators said wind supplied about 35 percent of Country Z's power in 2025.",
    )
    return ClaimScenario(
        text=text,
        type=ClaimType.SCIENTIFIC,
        span="has the largest solar capacity in its region",
        literal_core="Country Z has the largest solar capacity in its region",
        implied="Country Z's electricity grid is the cleanest in its region",
        hint="checkable",
        seeds=[[s1, s2], [s3], [s5]],
        rounds=[
            Round(
                searches=[("Country Z grid carbon intensity fuel mix", "context", [s4])],
                fetch_keys=[],
                select=["solar", "ranking", "intensity", "caveat", "wind41"],
                counter_found=True,
                notes="The capacity ranking is confirmed; a context search on grid carbon intensity shows the "
                "conclusion does not follow.",
                assess={
                    "solar": Assess(
                        "NEUTRAL", "SUPPORTING", 9.0, "confirms the capacity fact, silent on cleanliness"
                    ),
                    "ranking": Assess("NEUTRAL", "SUPPORTING", 8.0, "confirms the ranking"),
                    "intensity": Assess(
                        "CONTRADICTING", "NEUTRAL", 8.5, "grid is coal-heavy: the conclusion fails"
                    ),
                    "caveat": Assess(
                        "NEUTRAL", "NEUTRAL", 6.0, "explains why capacity is not cleanliness", quote=False
                    ),
                    "wind41": Assess("NEUTRAL", "NEUTRAL", 3.0, "about wind, not solar", quote=False),
                },
                context={
                    "present": True,
                    "archetype": "unsupported_implication",
                    "severity": 0.8,
                    "missing_context": "Context missing: solar capacity says nothing about the rest of the fuel "
                    "mix; Country Z still generates most of its electricity from coal (intensity).",
                    "grounding_source_ids": ["intensity", "caveat"],
                },
            )
        ],
        judge=[
            {
                "verdict": "MISLEADING_CONTEXT",
                "verdict_basis": "true_but_incomplete",
                "checkability": "checkable",
                "confidence": 0.8,
                "reasoning": "The literal fact holds: [solar] and [ranking] confirm the largest solar capacity. "
                "The conclusion does not: [intensity] shows a coal-heavy grid with above-average carbon intensity.",
                "missing_context": "Most of Country Z's electricity still comes from coal, so its grid is not the "
                "cleanest despite the solar capacity.",
                "key_source_ids": ["solar", "ranking", "intensity"],
            }
        ],
        expected="MISLEADING_CONTEXT",
    )


def coal() -> ClaimScenario:
    text = "Country Z banned all coal plants in 2020."
    s1 = Src(
        "registry",
        G1,
        "power-plant-registry",
        "Registry of operating power plants",
        "Eleven coal plants were still operating in Country Z at the end of 2025.",
    )
    s2 = Src(
        "law",
        G2,
        "coal-phase-out-act",
        "Coal Phase-Out Act",
        "The 2020 act set a phase-out of coal power by 2035; it did not ban existing plants.",
    )
    s3 = Src(
        "review",
        I1,
        "coal-review",
        "Coal in Country Z",
        "Country Z committed in 2020 to close its coal plants gradually by 2035.",
    )
    s4 = Src(
        "post",
        B1,
        "coal-ban",
        "Country Z bans coal!",
        "Country Z banned all coal plants in 2020, according to this post.",
        fetch="failed",
    )
    return ClaimScenario(
        text=text,
        type=ClaimType.POLITICAL,
        span="banned all coal plants in 2020",
        literal_core=text.rstrip("."),
        implied=None,
        hint="checkable",
        seeds=[[s1, s4], [s2], [s3]],
        rounds=[
            Round(
                searches=[("Country Z coal plants still operating 2025", "context", [])],
                fetch_keys=[],
                select=["registry", "law", "review", "post"],
                counter_found=True,
                notes="The 2020 law set a 2035 phase-out, and the plant registry lists coal plants operating "
                "in 2025. Only a blog post repeats the claim.",
                assess={
                    "registry": Assess(
                        "CONTRADICTING", relevance=9.0, rationale="coal plants operated after 2020"
                    ),
                    "law": Assess(
                        "CONTRADICTING", relevance=9.5, rationale="the act phases out, it does not ban"
                    ),
                    "review": Assess("CONTRADICTING", relevance=8.0, rationale="gradual closure by 2035"),
                    "post": Assess(
                        "SUPPORTING", relevance=6.0, rationale="unsourced blog repeating the claim"
                    ),
                },
                context={"present": False},
            )
        ],
        judge=[
            {
                "verdict": "FALSE",
                "verdict_basis": "evidence_refutes",
                "checkability": "checkable",
                "confidence": 0.86,
                "reasoning": "The 2020 act [law] set a phase-out by 2035 rather than a ban, and the official "
                "registry [registry] lists coal plants operating in 2025. Only an unsourced blog [post] agrees.",
                "missing_context": None,
                "key_source_ids": ["law", "registry"],
            }
        ],
        expected="FALSE",
    )


def vitamin() -> ClaimScenario:
    text = "A daily dose of vitamin Q reduces winter colds."
    s1 = Src(
        "trial",
        G3,
        "vitamin-q-trial",
        "Vitamin Q winter trial",
        "In a 2024 trial, adults taking vitamin Q daily had 22 percent fewer winter colds than the placebo group.",
    )
    s2 = Src(
        "meta",
        E1,
        "vitamin-q-meta",
        "Vitamin Q and colds: a meta-analysis",
        "Pooling nine trials found no meaningful reduction in winter colds from daily vitamin Q.",
    )
    s3 = Src(
        "guide",
        I1,
        "vitamin-q-guidance",
        "Guidance on vitamin Q",
        "The agency does not currently recommend vitamin Q for preventing colds.",
    )
    s4 = Src(
        "update",
        E2,
        "vitamin-q-2026",
        "Vitamin Q evidence update 2026",
        "A 2026 trial in older adults found fewer colds with vitamin Q, while trials in younger adults found none.",
    )
    conflict_r1 = {
        "intra_conflict": True,
        "severity": 0.7,
        "kind": "methodological",
        "conflict_pairs": [
            {
                "source_a_id": "trial",
                "source_b_id": "meta",
                "conflict_description": "A single positive trial versus a meta-analysis of nine trials finding no effect.",
            }
        ],
        "leaning": "genuinely_split",
        "adjudication_note": "The trial and the meta-analysis measure different populations; neither settles the question.",
        "adjudication_source_ids": ["trial", "meta"],
    }
    conflict_r2 = dict(
        conflict_r1,
        adjudication_note="The 2026 update [update] suggests the effect depends on age, "
        "which explains the split between the trial and the meta-analysis.",
        adjudication_source_ids=["trial", "meta", "update"],
    )
    return ClaimScenario(
        text=text,
        type=ClaimType.MEDICAL,
        span="A daily dose of vitamin Q reduces winter colds",
        literal_core=text.rstrip("."),
        implied=None,
        hint="checkable",
        seeds=[[s1], [s3], [s2]],
        rounds=[
            Round(
                searches=[("vitamin Q colds randomized trial population age", "context", [])],
                fetch_keys=["meta"],
                select=["trial", "meta", "guide"],
                counter_found=True,
                notes="A positive trial and a negative meta-analysis disagree; agency guidance is neutral.",
                assess={
                    "trial": Assess("SUPPORTING", relevance=9.0, rationale="fewer colds in the trial arm"),
                    "meta": Assess("CONTRADICTING", relevance=9.0, rationale="no effect across nine trials"),
                    "guide": Assess(
                        "NEUTRAL", relevance=6.0, rationale="no recommendation either way", quote=False
                    ),
                },
                context={"present": False},
                conflict=conflict_r1,
            ),
            Round(
                searches=[("vitamin Q colds trial 2026", "followup", [s4])],
                fetch_keys=[],
                select=["trial", "meta", "guide", "update"],
                counter_found=True,
                notes="Round 2 found a 2026 update showing the effect varies with age.",
                assess={
                    "trial": Assess("SUPPORTING", relevance=9.0, rationale="fewer colds in the trial arm"),
                    "meta": Assess("CONTRADICTING", relevance=9.0, rationale="no effect across nine trials"),
                    "guide": Assess(
                        "NEUTRAL", relevance=6.0, rationale="no recommendation either way", quote=False
                    ),
                    "update": Assess("SUPPORTING", relevance=8.0, rationale="effect only in older adults"),
                },
                context={"present": False},
                conflict=conflict_r2,
            ),
        ],
        judge=[
            {
                "__research__": {
                    "target": "recency",
                    "missing": "No source newer than 2025 tests whether the trial result was replicated.",
                    "suggested_queries": ["vitamin Q colds trial 2026"],
                }
            },
            {
                "verdict": "DISPUTED",
                "verdict_basis": "evidence_split",
                "checkability": "checkable",
                "confidence": 0.62,
                "reasoning": "Credible sources disagree: a trial [trial] and a 2026 update [update] report fewer "
                "colds, while a meta-analysis of nine trials [meta] finds no effect.",
                "missing_context": None,
                "key_source_ids": ["trial", "meta", "update"],
            },
        ],
        expected="DISPUTED",
    )


def neutral_2040() -> ClaimScenario:
    text = "Country Z will be carbon neutral by 2040."
    s1 = Src(
        "target",
        G2,
        "net-zero-plan",
        "National climate plan",
        "The government has set a legal target of carbon neutrality by 2040.",
    )
    s2 = Src(
        "outlook",
        E1,
        "emissions-outlook",
        "Emissions outlook 2040",
        "Projections show Country Z could reach carbon neutrality between 2040 and 2048 depending on policy.",
    )
    s3 = Src(
        "tracker",
        I1,
        "climate-tracker",
        "Climate action tracker",
        "Current policies are rated insufficient to meet the 2040 neutrality target.",
    )
    return ClaimScenario(
        text=text,
        type=ClaimType.POLITICAL,
        span="will be carbon neutral by 2040",
        literal_core=text.rstrip("."),
        implied=None,
        hint="future_prediction",
        seeds=[[s1], [s2], [s3]],
        rounds=[
            Round(
                searches=[("Country Z 2040 carbon neutrality projections", "context", [])],
                fetch_keys=[],
                select=["target", "outlook", "tracker"],
                counter_found=False,
                notes="Sources describe a target and projections; the outcome lies in the future.",
                assess={
                    "target": Assess(
                        "NEUTRAL", relevance=8.0, rationale="a target, not an outcome", quote=False
                    ),
                    "outlook": Assess("NEUTRAL", relevance=7.0, rationale="a projection range", quote=False),
                    "tracker": Assess(
                        "NEUTRAL", relevance=7.0, rationale="assesses policy, not the outcome", quote=False
                    ),
                },
                context={"present": False},
            )
        ],
        judge=[
            {
                "verdict": "UNVERIFIABLE",
                "verdict_basis": "not_checkable",
                "checkability": "future_prediction",
                "confidence": 0.7,
                "reasoning": "This is a forecast about 2040. Sources confirm a legal target [target] and projections "
                "[outlook], but no evidence can establish a future outcome.",
                "missing_context": None,
                "key_source_ids": ["target", "outlook"],
            }
        ],
        expected="UNVERIFIABLE",
    )


def lake() -> ClaimScenario:
    text = "Lake Q in Country Z is the deepest freshwater lake in the region."
    s1 = Src(
        "survey",
        B1,
        "lake-q-depth",
        "Lake Q depth survey",
        "A hobbyist sonar survey suggested Lake Q is the deepest lake in the region.",
    )
    return ClaimScenario(
        text=text,
        type=ClaimType.SCIENTIFIC,
        span="is the deepest freshwater lake in the region",
        literal_core=text.rstrip("."),
        implied=None,
        hint="checkable",
        seeds=[[s1], [], []],
        rounds=[
            Round(
                searches=[("Lake Q depth comparison regional lakes", "context", [])],
                fetch_keys=[],
                select=["survey"],
                counter_found=False,
                notes="Only one low-credibility survey was found.",
                assess={"survey": Assess("SUPPORTING", relevance=7.0, rationale="unofficial sonar survey")},
                context={"present": False},
            ),
            Round(  # automatic re-research (fewer than two sources): authoritative target
                searches=[("Lake Q official bathymetry survey", "official", [])],
                fetch_keys=[],
                select=["survey"],
                counter_found=False,
                notes="No authoritative bathymetry source exists for Lake Q.",
                assess={"survey": Assess("SUPPORTING", relevance=7.0, rationale="unofficial sonar survey")},
                context={"present": False},
            ),
        ],
        judge=[],  # fast path: fewer than two sources → UNVERIFIABLE without a judge call
        expected="UNVERIFIABLE",
    )


# ---- builders ----------------------------------------------------------------------------------


def _claim_model(cid: str, sc: ClaimScenario) -> Claim:
    return Claim(id=cid, text=sc.text, type=sc.type, verbatim_span=sc.span, literal_core=sc.literal_core)


def _assign_ids(sc: ClaimScenario) -> list[Src]:
    """Ledger order: seeds (direct, official, counter), then each round's researcher searches."""
    order: list[Src] = []
    seen: set[str] = set()

    def add(hits: list[Src]) -> None:
        for h in hits:
            canon = canonicalize_url(h.url)
            if canon not in seen:
                seen.add(canon)
                order.append(h)

    for hits in sc.seeds:
        add(hits)
    for rnd in sc.rounds:
        for _q, _p, hits in rnd.searches:
            add(hits)
    sc.ids = {s.key: f"S{i}" for i, s in enumerate(order, start=1)}
    return order


def _hit_json(src: Src, position: int) -> dict[str, Any]:
    published = (
        datetime.fromisoformat(src.published).replace(tzinfo=UTC).isoformat() if src.published else None
    )
    return {
        "url": src.url,
        "title": src.title,
        "snippet": src.snippet(),
        "domain": src.domain,
        "published_at": published,
        "position": position,
        "backend": SearchBackendName.SERPER.value,
    }


def _write_snapshots(store: SnapshotStore, sc: ClaimScenario, cid: str) -> None:
    claim = _claim_model(cid, sc)
    queries: list[tuple[str, int, list[Src]]] = [
        (q, MAX_RESULTS, hits) for (q, _purpose), hits in zip(seed_queries(claim), sc.seeds, strict=True)
    ]
    for rnd in sc.rounds:
        queries += [(q, AGENT_MAX_RESULTS, hits) for q, _p, hits in rnd.searches]
    for query, max_results, hits in queries:
        store.put(
            store.search_key(query, max_results),
            {
                "query": query,
                "max_results": max_results,
                "backend": "serper",
                "hits": [_hit_json(h, i) for i, h in enumerate(hits, start=1)],
            },
        )
    for src in _assign_ids(sc):
        status = src.fetch
        store.put(
            store.fetch_key(src.url),
            {"url": src.url, "status": status, "window": src.window() if status == "ok" else None},
        )


def _ids(sc: ClaimScenario, value: Any) -> Any:
    """Resolve source keys to ledger ids inside nested lists/dicts (strings that are keys only)."""
    if isinstance(value, str):
        out = value
        for key, sid in sc.ids.items():
            out = out.replace(f"[{key}]", f"[{sid}]").replace(f"({key})", f"({sid})")
        return sc.ids.get(value, out)
    if isinstance(value, list):
        return [_ids(sc, v) for v in value]
    if isinstance(value, dict):
        return {k: _ids(sc, v) for k, v in value.items()}
    return value


def _step(agent: AgentName, cid: str | None, response: Any) -> dict[str, Any]:
    response = response.model_copy(update={"usage": USAGE[agent]})
    step = ScriptStep(match_agent=agent, match_claim_id=cid, response=response)
    return step.model_dump(mode="json", exclude_none=True)


def _by_key(sc: ClaimScenario) -> dict[str, Src]:
    out: dict[str, Src] = {}
    for hits in sc.seeds:
        out.update({h.key: h for h in hits})
    for rnd in sc.rounds:
        for _q, _p, hits in rnd.searches:
            out.update({h.key: h for h in hits})
    return out


def claim_steps(sc: ClaimScenario, cid: str) -> list[dict[str, Any]]:
    _assign_ids(sc)
    srcs = _by_key(sc)
    steps: list[dict[str, Any]] = []
    judges = list(sc.judge)
    for n, rnd in enumerate(sc.rounds, start=1):
        calls: list[tuple[str, dict[str, Any]]] = [
            ("web_search", {"query": q, "purpose": p, "max_results": AGENT_MAX_RESULTS})
            for q, p, _hits in rnd.searches
        ]
        calls += [("fetch_page", {"source_id": sc.ids[k]}) for k in rnd.fetch_keys]
        if n == 1:
            calls.append(
                ("lookup_source_credibility", {"domains": sorted({s.domain for s in srcs.values()})})
            )
        if calls:
            steps.append(_step(AgentName.RESEARCHER, cid, multi_tool_response(calls)))
        steps.append(
            _step(
                AgentName.RESEARCHER,
                cid,
                tool_call_response(
                    "submit_evidence",
                    {
                        "selected_source_ids": [sc.ids[k] for k in rnd.select],
                        "counter_evidence_found": rnd.counter_found,
                        "coverage_notes": rnd.notes,
                    },
                ),
            )
        )
        assessments = []
        for key in rnd.select:
            a = rnd.assess[key]
            core = a.core or a.stance
            assessments.append(
                {
                    "source_id": sc.ids[key],
                    "relevance_score": a.relevance,
                    "stance": a.stance,
                    "core_stance": core,
                    "evidence_quote": srcs[key].sentence if a.quote else "",
                    "rationale": a.rationale,
                }
            )
        if rnd.analyst_first_bad_quote is not None:
            # a paraphrased quote is rejected by validation; the agent then corrects itself
            bad = [dict(a) for a in assessments]
            for a in bad:
                if a["source_id"] == sc.ids[rnd.analyst_first_bad_quote]:
                    a["evidence_quote"] = "wind made up about 41 percent of the power mix"
            steps.append(
                _step(
                    AgentName.EVIDENCE_ANALYST,
                    cid,
                    tool_call_response(
                        "submit_assessment",
                        {
                            "assessments": bad,
                            "context": {
                                "present": False,
                                "archetype": None,
                                "severity": 0.0,
                                "missing_context": None,
                                "grounding_source_ids": [],
                            },
                        },
                    ),
                )
            )
        ctx = dict(rnd.context or {"present": False})
        ctx.setdefault("archetype", None)
        ctx.setdefault("severity", 0.0)
        ctx.setdefault("missing_context", None)
        ctx.setdefault("grounding_source_ids", [])
        steps.append(
            _step(
                AgentName.EVIDENCE_ANALYST,
                cid,
                tool_call_response(
                    "submit_assessment", {"assessments": assessments, "context": _ids(sc, ctx)}
                ),
            )
        )
        if rnd.conflict is not None:
            steps.append(
                _step(
                    AgentName.CONFLICT_AUDITOR,
                    cid,
                    tool_call_response("submit_conflict_audit", _ids(sc, rnd.conflict)),
                )
            )
        # judge turns belonging to this round: a research request ends the round
        while judges:
            turn = judges.pop(0)
            if "__research__" in turn:
                steps.append(
                    _step(
                        AgentName.VERDICT_JUDGE,
                        cid,
                        tool_call_response("request_more_research", turn["__research__"]),
                    )
                )
                break
            steps.append(
                _step(AgentName.VERDICT_JUDGE, cid, tool_call_response("submit_verdict", _ids(sc, turn)))
            )
    return steps


def extract_step(scenarios: list[ClaimScenario]) -> dict[str, Any]:
    items = [
        {
            "text": sc.text,
            "type": sc.type.value,
            "verbatim_span": sc.span,
            "literal_core": sc.literal_core,
            "implied_conclusion": sc.implied,
            "checkability_hint": sc.hint,
        }
        for sc in scenarios
    ]
    return _step(AgentName.CLAIM_EXTRACTOR, None, tool_call_response("submit_claims", {"claims": items}))


def cross_step(pairs: list[dict[str, Any]]) -> dict[str, Any]:
    return _step(
        AgentName.CROSS_CLAIM_AUDITOR, None, tool_call_response("submit_cross_conflicts", {"pairs": pairs})
    )


def main() -> None:
    five = [wind(), solar(), coal(), vitamin(), neutral_2040()]
    five_text = " ".join(sc.text for sc in five)
    cids = [f"c{i}" for i in range(1, len(five) + 1)]
    for sc in five:
        _assign_ids(sc)
    wind_sc, solar_sc = five[0], five[1]
    cross = [
        {
            "source_a": f"c1:{wind_sc.ids['grid']}",
            "source_b": f"c2:{solar_sc.ids['wind41']}",
            "conflict_description": "The ministry reports a 41 percent wind share for 2025; a news report "
            "puts it at about 35 percent.",
            "severity": 0.6,
        }
    ]
    demos: list[dict[str, Any]] = []
    steps = [extract_step(five)]
    for cid, sc in zip(cids, five, strict=True):
        steps += claim_steps(sc, cid)
    steps.append(cross_step(cross))
    demos.append({"name": "five-verdicts", "text": five_text, "steps": steps})

    lake_sc = lake()
    demos.append(
        {
            "name": "auto-reresearch",
            "text": lake_sc.text,
            "steps": [extract_step([lake_sc]), *claim_steps(lake_sc, "c1")],
        }
    )

    singles = {
        "demo-verified": wind(),
        "demo-misleading": solar(),
        "demo-false": coal(),
        "demo-disputed": vitamin(),
        "demo-unverifiable": neutral_2040(),
    }
    for name, sc in singles.items():
        demos.append({"name": name, "text": sc.text, "steps": [extract_step([sc]), *claim_steps(sc, "c1")]})

    # snapshots (claim ids do not enter snapshot keys)
    if SNAP_DIR.exists():
        shutil.rmtree(SNAP_DIR)
    store = SnapshotStore(SNAP_DIR)
    for sc in [*five, lake_sc]:
        _write_snapshots(store, sc, "c1")

    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    (DEMO_DIR / "script.json").write_text(
        json.dumps({"format": DEMO_FORMAT, "demos": demos}, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    texts = [
        {
            "name": "five-verdicts",
            "text": five_text,
            "expected": {cid: sc.expected for cid, sc in zip(cids, five, strict=True)},
            "shows": [
                "all five verdicts",
                "intra-claim conflict audit (c4)",
                "judge-requested re-research (c4)",
                "cross-claim conflict (c1 vs c2)",
                "agent fetch_page (c1, c4)",
            ],
        },
        {
            "name": "auto-reresearch",
            "text": lake_sc.text,
            "expected": {"c1": lake_sc.expected},
            "shows": [
                "automatic re-research when fewer than two sources are found",
                "fast-path UNVERIFIABLE",
            ],
        },
    ]
    (DEMO_DIR / "demo_texts.json").write_text(json.dumps(texts, indent=1) + "\n", encoding="utf-8")
    splits = assign_splits(singles)
    golden = [
        {
            "id": name,
            "claim_text": sc.text,
            "type": sc.type.value,
            "expected_verdict": sc.expected,
            "source_of_truth_url": None,
            "split": splits[name],
            "notes": "offline demo (invented); not part of any evaluation set",
        }
        for name, sc in singles.items()
    ]
    (DEMO_DIR / "golden_demo.json").write_text(json.dumps(golden, indent=1) + "\n", encoding="utf-8")
    n_snap = sum(1 for _ in SNAP_DIR.rglob("*.json"))
    print(f"wrote {len(demos)} demos, {n_snap} snapshot files")


if __name__ == "__main__":
    main()
