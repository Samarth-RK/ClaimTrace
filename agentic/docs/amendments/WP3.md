# WP3 amendments (agents, prompts, orchestrator)

Every item is additive, or it makes a DESIGN rule concrete where DESIGN left it open.

## A-1: Agents get research tools by injection (DESIGN §8.0, §19)
`agents-no-search-impl` is a forbidden contract, and it counts indirect and TYPE_CHECKING imports.
`tools.research` imports `search.service`, which pulls in the backends and httpx, so an agent cannot
import `tools/` or `search/`. The workaround:
- `AgentEnv.tools: Mapping[str, Tool]` carries the tools.
- `orchestrator/deps.py::build_research_tools(deps)` builds `web_search`, `fetch_page` and
  `lookup_source_credibility`.
- `agents/env.py` types search and fetch through the structural Protocols `SearchServiceLike` and
  `PageFetcherLike`.

The DESIGN §19 note, which says agents may import tools, does not hold under this contract.
**WP7/planner:** either set `allow_indirect_imports` on the contract or keep the injection.

## A-2: Deps additions (DESIGN §10.1)
`Deps` gains two optional fields:
- `http: httpx.AsyncClient | None`, closed by `aclose_deps`.
- `clock: Callable[[], datetime]`, which defaults to UTC now and is used for recency and the result
  timestamp.

`build_default_deps(settings)` and `aclose_deps(deps)` are added.

## A-3: JudgeInput additions (DESIGN §8.6)
- `windows: dict[str, str]` maps each source id to its page window or snippet, over all assessed
  candidates.
- `research_note: str | None` carries the "additional research was not available" note when a
  research request is denied (§10.3, F25).
- `run_judge` returns `AgentResult[JudgeDecision | ResearchRequest | None]`. `None` means the agent
  defaulted.

## A-4: Final-turn relaxations (DESIGN §8.x "final turn")
Turns other than the final one reject a submission that breaks any of these rules. On the final turn
the agent's submission is still accepted, and each fix-up is recorded as a warning.
- **Extractor:** invalid items are dropped. Each drop adds the warning `final turn: dropped invalid claims[i]`.
- **Researcher:** requirements (a)–(d) become `final turn:` warnings. Unknown or duplicate ids
  are still rejected.
- **Analyst:**
  - A missing id is filled in as NEUTRAL with relevance 0.
  - A non-verbatim quote makes the source NEUTRAL; the warning is `quote not found → NEUTRAL for Sx`.
  - An incomplete context gap is dropped.
  - Unknown grounding ids are dropped.
  - A NEUTRAL source whose quote cannot be found has the quote cleared, silently.
- **Conflict Auditor:**
  - Pairs are validated only when `intra_conflict=true`.
  - On the final turn, if no valid pair is left, `intra_conflict` becomes false.
  - `intra_conflict=false` forces severity 0 and clears the pairs (a `coerced:` warning).
- **Judge:** H1–H4 are rejected on every turn. C1–C4 become `final turn:` warnings. If the final
  turn still breaks a hard rule, the run ends with no verdict: UNVERIFIABLE + system_error +
  `llm_validation_error`.
- Warnings with the prefix `coerced:` record silent normalisation. They do **not** raise the
  `CONSISTENCY_WARNING` degradation; every other warning does.

## A-5: Frozen bundles (DESIGN §13.3 level 2)
- **Bundle key:** `frozen_bundle_key = sha256(normalize_for_match(text)).hexdigest()[:16]`. This
  follows the DESIGN text and answers WP6 A-2 (`BUNDLE_KEY_CHARS = 16`).
- **No re-search:** the claim's ledger is rebuilt from the bundle with `EvidenceLedger.load`. Seed
  searches, the researcher, prefetch and re-research are all skipped.
- **No Conflict Auditor search or fetch:** it gets 0 of each. New ledger ids would collide with the
  frozen ids.

## A-6: `bundle_sink` (answers WP6 A-1)
`run_verification(..., bundle_sink: Callable[[Claim, EvidenceBundle], None] | None = None)`.
- **When it runs:** once per claim, after judgement, so it includes any round 2.
- **What it receives:** the final bundle. Its sources come from the ledger, so fetched
  `page_window`s are included, and `research_rounds` is the final value.
- **When it is skipped:** for frozen claims, and for claims that have no bundle (errored before
  research output).
- **Errors:** an exception in the sink is swallowed and logged at debug level.

## A-7: Orchestrator details
- **Per-claim deadline:** one `CLAIM_HARD_TIMEOUT_S` deadline per claim, capped at the request
  deadline. It covers research and judgement together; an expired deadline gives the error flag
  `timeout`.
- **Prefetch:** receives every selected id, so `FETCH_PARTIAL` is computed over the whole selection.
- **Auto re-research (F11):** uses `target="authoritative"`.
- **`TraceSummary.tool_calls`:** counts the `tool_result` events that were not skipped.
- **`ExtractionOutcome`:** gains `consistency_warnings`.
- **Extraction failure mapping:**

  | Extractor failure | Request error |
  |---|---|
  | internal_error | INTERNAL_ERROR |
  | unavailable, timeout or budget | LLM_UNAVAILABLE |
  | parse, validation, refusal, or zero claims | NO_CLAIMS |

## A-8: WP2 integration (amendment WP2-1)
- **Degradations:** the researcher passes `scratch.degradations` into `to_bundle`, on submit and in
  the failure default. The orchestrator also merges the degradations from seed searches and from the
  conflict-auditor scratch.
- **counter_evidence_found:** in the failure default it comes from
  `ledger.ids_first_found_by(SearchPurpose.COUNTER)`.
- **source_error:** set when every query has `backend=None` and nothing was registered.
