# ClaimTrace Agentic — Lessons from v1 and How v2 Applies Them

> Status: authoritative companion to `DESIGN.md` (v2 spec). Written 2026-12-11.
> Every lesson cites its v1 evidence (paths are relative to the repo root, i.e. the v1
> project at `C:\Claude\ClaimTrace`). The "v2 response" column names the DESIGN.md section
> that implements it. If a future change contradicts a lesson here, update this file in the
> same commit and say why.

---

## 0. One-paragraph summary

v1 shipped a fixed 6-stage pipeline that reached a **trusted 76.0% (19/25)** on a 25-claim
real-world misinformation set (`plan/ACCURACY_REPORT.md`, run `v4-bugfix`). It got there by
honest measurement (it discovered and discarded its own contaminated 74.3% number),
one-change-at-a-time discipline, an LLM judge with a thin deterministic floor ("Option 2"),
and deterministic credibility the LLM cannot override. Its ceiling was set by three things:
(1) **retrieval noise** of ±8–12 pp per run that swamped every fix; (2) **MISLEADING_CONTEXT**
stuck at 2/6 because a binary, ungrounded "context gap" sentence and a 3-way stance enum
could not separate "literal fact false" from "literal fact true, implied conclusion false";
(3) **free-tier quota** (Gemini 20 req/day, Groq 100k tokens/day/key) that made every
measurement a multi-day key-rotation exercise. v2 keeps everything that worked, makes the
measurement reproducible first, and redesigns the MISLEADING path structurally rather than
with more prompt prose.

---

## 1. Measurement and evaluation

### L-01 Single golden runs are not trustworthy (±8–12 pp noise)
- **Evidence:** `plan/ACCURACY_REPORT.md` §1 and run log: `misleading-04` went
  FALSE → MISLEADING → FALSE across three runs of identical code; `misleading-06` and
  `false-03` flipped the same way. `v4-bugfix` fixed `misleading-01` yet the headline stayed
  flat at 76% because noise flipped `misleading-04`. Memory note
  `accuracy_iteration_learnings.md`: "A single 25-claim run carries ≈±2–3 claims (±8–12pp)".
- **Root cause:** Serper results and LLM ranking roles vary run to run; a slightly different
  source mix moves `contradiction_score` across verdict thresholds.
- **v2 response:** (a) evidence snapshot record/replay is a first-class backend, not a script
  (`DESIGN.md` §13.3); (b) the eval harness runs N times by default and reports mean ± std,
  per-claim flip rate, and a noise band on every comparison (§13.4–13.6); (c) seeded
  deterministic queries reduce search variance at the source (§8.2, L-22).

### L-02 The `det` column is a noise detector — but only for post-ranking changes
- **Evidence:** memory `accuracy_iteration_learnings.md` ("The `det` column is the noise
  tell"); P1b result: "The det-tell does NOT work for ranking changes".
- **v2 response:** every `ClaimVerdict` carries `advisory_verdict`, `verdict_rule`
  (advisory rule string) and `rule_agrees`; the eval report prints judge accuracy AND
  advisory accuracy side by side plus the "got≠det and got==expected" count (§13.5). The
  report labels which experiment classes the det-tell is valid for.

### L-03 Few-shot contamination inflated a headline number
- **Evidence:** `tests/golden_set/README.md` "Why it was rebuilt": golden claims were baked
  verbatim into `verdict_synthesizer.py` worked examples and extraction examples; the legacy
  `groq-baseline-full` 74.3%/35-claim number is contaminated. Clean baseline was 52%.
  `docs/ClaimTrace_Full_System_Audit_2026-07.md` §1.3 documents the resulting doc rot.
- **v2 response:** test `EV-02` (`tests/eval/test_contamination.py`) fails CI if any golden
  claim, or any 8-word shingle of one, appears in any prompt module or few-shot example
  (§13.7). Prompt few-shots must be invented, out-of-set examples. Golden set gains a
  `split` field (`dev` / `heldout`); held-out claims are run only at release.

### L-04 One change at a time; keep only if no regression in working categories
- **Evidence:** `plan/ACCURACY_REPORT.md` §6 methodology; Step-8 lesson in memory: a bundled
  "DISPUTED fix" silently broke MISLEADING. P1b was reverted because it tied the baseline but
  regressed FALSE and MISLEADING.
- **v2 response:** `eval compare` prints the keep-rule verdict automatically: KEEP only if
  overall delta > noise band AND no category in {FALSE, VERIFIED, DISPUTED} drops by more
  than its noise band (§13.6). Every run records `prompt_version` and a settings fingerprint
  so "what changed" is mechanical.

### L-05 The golden set is too small for per-category conclusions
- **Evidence:** 25 claims (5 FALSE / 4 VERIFIED / 6 DISPUTED / 6 MISLEADING / 4 UNVERIFIABLE);
  one flip = 4 pp; `docs/ClaimTrace_Improvement_Roadmap.md` §3.1 targets 50 with a held-out
  split; `plan/agentic/AGENTIC_PLAN.md` targets ~60 with ≥10 per verdict.
- **v2 response:** port the 25 claims unchanged as the comparable anchor
  (`eval_data/golden/claims_v1.json`); the schema supports growth to ≥10 per verdict with a
  held-out split; per-category cells are reported with counts, never only percentages (§13.2).

### L-06 The snapshot harness existed but never completed a run
- **Evidence:** `scripts/build_evidence_snapshot.py` / `run_golden_snapshot.py` built
  2026-06-18; "First end-to-end run is still PENDING" (memory; audit §Executive summary #1).
  It only froze retrieval+ranking, so ranking experiments still needed live runs.
- **v2 response:** two snapshot levels, both wired into the normal code path (not separate
  scripts): (1) **raw I/O snapshot** — every search and page fetch is recorded/replayed by the
  `SearchService`/`PageFetcher` themselves (`SNAPSHOT_MODE`), so even the agentic Researcher
  is replayable; (2) **evidence-bundle freeze** — replay from the Analyst onward with the exact
  bundle the Researcher produced (§13.3). Snapshot miss rate is a reported metric.

### L-07 Report format and recording discipline
- **Evidence:** memory `run-report-format.md` (5-part recap Did/Result/Why/Decision/Next;
  only record complete full runs).
- **v2 response:** `eval report` emits exactly that 5-part markdown summary plus the per-type
  table; `results_history.jsonl` only appends runs whose `complete=true` (§13.5).

---

## 2. Accuracy mechanics (what moved the number)

### L-08 Option 2: the LLM judge decides; the deterministic rule is a floor + fallback + second opinion
- **Evidence:** `plan/CHANGES_verdict_option2.md` — the "boiling point of water is 100°C"
  claim: judge said VERIFIED, context agent over-fired `context_risk=1.0`, deterministic
  MISLEADING rule overrode into a wrong answer. Option 2 beat deterministic by +16 pp
  (`plan/ACCURACY_REPORT.md` §3) consistently.
- **Deviation worth keeping:** on LLM failure v1 returns **UNVERIFIABLE + error_flag**, not the
  deterministic verdict, because a VERIFIED/FALSE carrying an error_flag contradicts the UI
  and breaks the FR-35 "all claims failed → one Retry" flow.
- **v2 response:** identical contract (§10.4): judge decides; `apply_verified_floor`
  (VERIFIED with `source_count<2` or `avg_credibility<6.0` → UNVERIFIABLE) is the only veto;
  judge failure → UNVERIFIABLE + distinct error flag; advisory verdict recorded and surfaced.

### L-09 MISLEADING_CONTEXT is the weakest and noisiest category (2/6)
- **Evidence:** `plan/ACCURACY_REPORT.md` §4: (a) "true premise, false implication" claims
  (`misleading-04` "most hospitalised were vaccinated, which proves…") get CONTRADICTING roles
  because sources refute the implication → FALSE; (b) context gap missed (`misleading-02`
  per-capita) → VERIFIED; (c) the context detector over-fires on genuine disputes and
  predictions (`disputed-04`, `unverifiable-01`). Audit §3.1 C3: binary `context_risk` from
  one ungrounded LLM sentence.
- **What was tried:** P1 judge literal-truth check (kept, necessary-not-sufficient); P2
  context archetypes + "do NOT flag" guard (kept, moved MISLEADING 0→2/6); P1b ranking stance
  judges literal core globally (REVERTED — too blunt, regressed FALSE).
- **v2 response (structural, not prompt prose)** — `DESIGN.md` §9:
  1. Extraction decomposes each claim into `literal_core` and nullable `implied_conclusion`.
  2. The Analyst emits **two stances per source**: `stance` (on the claim as stated — feeds the
     v1 support/contradiction metrics unchanged, so FALSE/DISPUTED behaviour is preserved) and
     `core_stance` (on the literal core only — feeds new `core_support_score`). This is P1b
     done surgically: the literal-core signal is *added*, not substituted.
  3. Deterministic `true_premise_signal` = implied conclusion present AND
     `core_support_score ≥ 0.5` AND `contradiction_score ≥ 0.3`.
  4. Context gap is **graded and grounded**: `{present, archetype, severity∈[0,1],
     missing_context, grounding_source_ids}`; ungrounded gaps are capped at severity 0.5;
     `context_risk = severity` (binary input reduces exactly to v1).
  5. The Researcher must issue a `context` search when deterministic context cues fire
     (numbers, superlatives, absolutes, causal language, time windows) — so the per-capita or
     base-rate source exists to be found (v1 relied on luck).
  6. Judge validation: choosing FALSE when an implied conclusion exists requires at least one
     key source whose `core_stance` is CONTRADICTING; otherwise the tool call is rejected with
     "the literal core is not contradicted — consider MISLEADING_CONTEXT" (P1's literal-truth
     check, enforced instead of requested).
  7. The judge must output `verdict_basis` (`true_but_incomplete` for MISLEADING) and a
     non-empty `missing_context` for MISLEADING.

### L-10 The checkability gate (P3) was the cleanest win
- **Evidence:** `v3-after-p3` 76%: UNVERIFIABLE 2/4 → 4/4, `det`-confirmed, zero regression,
  guardrails prevented DISPUTED leaking into UNVERIFIABLE.
- **v2 response:** checkability is a typed field (`Checkability` enum) the extractor hints and
  the judge must output; `not_checkable` basis maps only to UNVERIFIABLE; the prompt keeps P3's
  guardrails verbatim in spirit ("mixed evidence on a checkable past/present claim is DISPUTED,
  not UNVERIFIABLE") (§8.6).

### L-11 DISPUTED is retrieval-bound
- **Evidence:** DISPUTED 1/7 → 5/6 after the dissent query + `_reserve_opposing_slot`
  (`app/agents/evidence_ranking.py:284-307`). Remaining misses (nuclear-safest, coffee, UBI)
  had *no contradicting source retrieved* (`plan/ROADMAP.md` Step 8). Audit §3.1 C2.
- **v2 response:** (a) seeded deterministic dissent query (v1 template) always runs; (b) the
  Researcher's `submit_evidence` is rejected unless the ledger contains at least one
  `counter`-purpose search (seed satisfies it) and the agent states `counter_evidence_found`;
  (c) when the Analyst finds zero CONTRADICTING sources, the judge may call
  `request_more_research(target="counter")` once; (d) the opposing-slot reservation is ported
  unchanged (§12.6).

### L-12 Credibility-weighted support/contradiction shipped and drifted from the spec
- **Evidence:** `app/agents/verdict_synthesizer.py:207-234` weights votes by
  `composite_score` (ROADMAP Step 4); spec §8.7 still says count/n. Audit W5 row 8.
- **v2 response:** the shipped weighted formula is the spec (§12.4), with count/n as the
  zero-weight fallback; `agreement_factor` still keys off raw contradict *count*, as shipped.

### L-13 The judge saw less evidence than the ranker
- **Evidence:** ranking sees 1800-char windows (`RANKING_CONTENT_CHARS`), judge sees 500-char
  summaries (audit A2) — decided before Option 2 gave the judge final authority.
- **v2 response:** judge receives, per top-5 source, the Analyst's verbatim evidence quote,
  rationale and a `JUDGE_WINDOW_CHARS` (default 1200) window (§8.6). UI `summary` stays 500.

### L-14 Size constraints must agree across models
- **Evidence:** ROADMAP Step 8: the 1800-char window exceeded `RawSource.snippet`
  `max_length=1000` → `ValidationError` → 0 sources for every claim, caught only by a live run.
- **v2 response:** all text-length limits are named constants in `config.py` / models, with a
  unit test (`UT-MDL-07`) asserting `CONTENT_WINDOW_CHARS ≤ SourceRecord.page_window.max_length`
  and `JUDGE_WINDOW_CHARS ≤ CONTENT_WINDOW_CHARS`.

### L-15 Deterministic queries were the measured configuration
- **Evidence:** every trusted number (52→76%) ran with `SKIP_LLM_QUERY_GEN=true`
  (`app/agents/evidence_retrieval.py:299-312`, audit §4.3 #2); LLM query generation was never
  measured.
- **v2 response:** the orchestrator runs v1's three deterministic templates (direct /
  official-statistics / dissent) as **seed searches** before the Researcher's first turn; the
  agent adds targeted follow-ups on top (§11.3). `SEED_QUERIES=false` exists only for
  ablation.

---

## 3. Robustness and failure semantics

### L-16 Distinct error flags matter — do not collapse them
- **Evidence:** memory `project_phases.md`: `LLMParseError→llm_parse_error`,
  429/5xx/timeout→`llm_unavailable`, bad enum→`llm_validation_error`; "DO NOT re-collapse".
  Extraction outage originally returned "no claims found" (CHG-010) → fixed to 503.
- **v2 response:** `ErrorFlag` enum (§7.1) with one meaning per value, extended with
  `llm_refusal`, `budget_exhausted`, `source_error`; extraction-stage provider failure →
  request-level 503 `llm_unavailable` (§14).

### L-17 Degraded states were silently mislabeled
- **Evidence:** `source_error` never emitted because `retrieve_evidence` returned `[]` for both
  "search down" and "no results" (CHANGELOG known limitation; audit A4); ranking LLM failure
  flattened all sources to NEUTRAL with no flag.
- **v2 response:** `SearchService` raises `AllBackendsFailed` vs returns an empty list;
  the claim gets `error_flag=source_error` only when every backend failed for every query.
  Non-fatal degradations (Analyst defaulted, conflict audit defaulted, fetch partial,
  fallback backend used) go into `ClaimVerdict.degradations: list[str]` and trace
  `degradation` events (§10).

### L-18 Timeouts tuned for one environment broke another; partial results matter
- **Evidence:** `docs/Phase9/HANDOFF.md` D-2/D-3: 2 s Serper soft budget dropped all results
  locally; retrieval discarded 2/3 successful queries when the third was slow. Fixed by
  `app/utils/timeouts.py` env knobs and `_gather_within` partial results.
- **v2 response:** every budget is an env var (§15); agents have `on_failure(failure, ctx)`
  hooks that build **partial outputs from scratch state** (the Researcher returns what its
  ledger holds when it times out) (§6.6).

### L-19 Per-claim isolation and conservative defaults worked
- **Evidence:** audit §2.1: per-claim `asyncio.gather`, 8 s cap, conservative defaults,
  per-claim errors never non-200.
- **v2 response:** same principle with agent-level defaults (§10.2) and a per-claim hard
  deadline; one claim's failure never fails the request.

### L-20 Language gate false positives
- **Evidence:** `misleading-01` "Electric vehicles produce zero emissions." was rejected as
  French (langdetect 0.57). Fix: reject only when top language is non-English with p ≥ 0.9
  (`app/utils/text.py::is_confidently_non_english`).
- **v2 response:** ported verbatim (`deterministic/text.py`), test `UT-TXT-05` pins the
  misleading-01 string.

### L-21 verbatim_span guard needs normalisation and should teach, not silently drop
- **Evidence:** `app/agents/claim_extraction.py` normalises curly quotes, dashes, soft
  hyphens, reference brackets before `str.find`; checks against the *cleaned* text the LLM
  saw; failing claims were silently dropped.
- **v2 response:** same normalisation (`normalize_for_match`), but failures are returned to the
  model as an `is_error` tool result naming the offending span, so it can fix it; after the
  turn cap, invalid claims are dropped and counted (§8.1). The same exact-match idea is
  extended to the Analyst's `evidence_quote` per source (§8.3).

### L-22 Hallucinated URLs were guarded by URL-set cross-checks
- **Evidence:** ranking/intra/cross/judge each checked URLs against input sets (audit
  executive summary #2).
- **v2 response:** an **evidence ledger** assigns stable IDs (`S1…Sn`) to every search hit;
  all agent outputs reference source IDs only; unknown IDs are validation errors. `fetch_page`
  accepts only ledger IDs, which also closes SSRF (§11.2, §16).

### L-23 Groq JSON-object mode broke array outputs
- **Evidence:** `app/utils/providers/groq_provider.py` comment: `json_object` mode forces a
  dict, breaking agents that expect arrays; v1 relied on prompt instructions.
- **v2 response:** all structured output goes through **tool calls with object schemas**
  (arrays are always a field of an object). Malformed tool-call JSON (Groq `tool_use_failed`)
  is mapped to a retryable `malformed_tool_call` and fed back to the model (§5.5).

---

## 4. Cost, quota and latency

### L-24 Free-tier quotas dominated the project
- **Evidence:** memory `gemini_free_tier_quota.md` (Gemini ~20 req/day/model; 2.0 models had
  zero quota); `accuracy_iteration_learnings.md` (Groq 100k tokens/day/key rolling; ~10
  claims/key; tiny probes lie about remaining quota; a key with <5k left cannot finish a
  claim; "paid tier ≈ $0.25/run removes the dominant bottleneck").
- **v2 response:** the default stack is paid-but-cheap Anthropic (fast tier `claude-haiku-5-5`,
  smart tier `claude-opus-5-5`, per-agent tier routing) with documented per-claim cost
  estimates (§15.3); Groq remains supported through `OpenAICompatProvider`. Providers fail
  fast when `Retry-After` exceeds `LLM_MAX_RETRY_WAIT_S` (a daily-quota 429 is not worth
  waiting for) and report it as `llm_unavailable` with detail `quota`. Every run reports
  tokens and estimated USD.

### L-25 Agentic loops multiply calls — budgets must be explicit
- **Evidence:** audit W7: "No maximum on total LLM calls per request"; v1 made 5–7 calls per
  claim; an agentic loop could make 20+.
- **v2 response:** `RequestBudget` (max LLM calls, max tokens, deadline) shared by all agents
  in a request; per-agent max turns / tool calls / per-tool call caps; near-exhaustion forces
  agents into their final (submit) turn (§6.4).

### L-26 The rate limiter was per request, not per process (latent v1 bug)
- **Evidence:** `app/utils/llm_provider.py::get_llm_provider()` constructs a new provider (and
  a new `_TokenBucket`) on every call; `app/main.py` calls it per request — so the RPM bucket
  never throttled across concurrent requests.
- **v2 response:** `ProviderRegistry` holds one provider instance per tier per process; the
  token bucket and concurrency semaphore live on that instance (§5.6). Test `UT-PRV-09`.

### L-27 Latency could not meet the spec on free tiers, and the loading UI lied
- **Evidence:** audit §4.2: a 5-claim request queued >2 min behind a 10 RPM bucket; NFR-1
  p95<7.5 s unmeetable; `LoadingState.tsx` advanced fixed timers then stalled (audit §5.2 P1).
- **v2 response:** latency is a non-goal relative to v1 (agentic runs take tens of seconds);
  instead the extension streams **real** agent events over SSE (`/api/verify/stream`) and the
  loading state advances only on events (§14.3, §17).

### L-28 Merge calls that share inputs
- **Evidence:** audit A1: context analysis and intra-conflict took identical inputs; merging
  saves ~18% of per-claim calls.
- **v2 response:** the Analyst does stance + relevance + context in one agent; the
  ConflictAuditor runs only when a deterministic gate finds both SUPPORTING and CONTRADICTING
  among credible (>6.0) sources (audit §2.3 suggestion) (§8.4).

### L-29 Prompt caching was never available
- **Evidence:** audit §4.3 #4: ~2.5k-char judge system prompt re-sent per claim.
- **v2 response:** `AnthropicProvider` puts `cache_control` on the last tool definition and the
  system prompt; prompts are byte-stable (no timestamps/IDs in system prompts — per-request
  data goes in the user message) (§5.4).

### L-30 Cross-reference cost without demonstrated value
- **Evidence:** audit A3: no golden evidence it changed outcomes.
- **v2 response:** the CrossClaimAuditor runs only when ≥2 claims have ≥2 sources each; the
  trace records whether it produced pairs and whether any verdict cited them, and the eval
  reports both rates (§8.5, §13.5).

---

## 5. Data quality

### L-31 Domain resolver silently ignored subdomain entries (latent v1 bug)
- **Evidence:** `app/utils/domain_tiers.py::normalize_domain` reduces any host to its last two
  labels (or three for ccTLD+SLD), then looks up the table. Table entries such as
  `pubmed.ncbi.nlm.nih.gov`, `ecdc.europa.eu`, `eurostat.ec.europa.eu`, `abcnews.go.com` can
  therefore never match (they collapse to `nih.gov`, `europa.eu`, `go.com`).
- **v2 response:** the resolver walks the full hostname from most-specific to least-specific
  suffix (`a.b.c.d` → `b.c.d` → `c.d`) and returns the first table hit, then suffix patterns,
  then the TLD heuristic, then unknown 4.5 (§12.1). Test `UT-DOM-03` pins the four cases.

### L-32 Keep the tier table, WP:RSP expansion, TLD heuristic, unknown=4.5, deprecated drop
- **Evidence:** `app/utils/domain_tiers.py` (§9.1/§9.1.1 layered resolver); unknown default
  4.5 so legitimate uncatalogued sites can clear the 4.0 UNVERIFIABLE threshold;
  wikipedia/britannica recalibrated to 6.0; sources with credibility < 3.0 are dropped
  (`evidence_ranking.py` FR-19).
- **v2 response:** ported table values unchanged (§12.1); LLM can query but never override
  credibility (`lookup_source_credibility` tool returns read-only numbers).

### L-33 Page content augmentation and bot-page detection
- **Evidence:** `_augment_sources` + `_extract_relevant_window` + `_content_is_useful`
  (keyword overlap rejects Cloudflare/cookie pages) in `app/agents/evidence_retrieval.py`.
- **v2 response:** ported into `PageFetcher` (§11.4) with SSRF protection added (v1 fetched
  arbitrary URLs with no private-IP check).

### L-34 Serper relative dates are lost
- **Evidence:** `app/utils/serper.py::parse_serper_results` uses `dateutil.parse`; strings like
  "3 days ago" fail → `published_at=None` → recency capped at 6.0 "estimated".
- **v2 response:** `parse_published_date` handles "N minutes/hours/days/weeks/months/years ago"
  relative to `retrieved_at` (§11.1). Test `UT-SRCH-04`.

---

## 6. Service, privacy, docs

### L-35 Error envelope must carry `error`
- **Evidence:** PHASE8 F-1: FastAPI `HTTPException(detail=…)` emitted `{"detail":…}` without the
  `error` code the extension keys on; fixed with explicit `JSONResponse` envelopes.
- **v2 response:** every non-200 body is `ErrorEnvelope{error, detail, request_id,
  retry_after_seconds?}` via a single mapping table (§14.4); contract tests `CT-03..CT-10`.

### L-36 Stringly-typed orchestrator sentinels
- **Evidence:** audit A6: `run_pipeline` returned `VerificationResult | {"error": "..."}`.
- **v2 response:** `run_verification` returns `VerificationResult | RequestFailure`
  (typed model with `RequestErrorCode`) (§10.5).

### L-37 Privacy: claim text leaked into logs
- **Evidence:** `app/agents/claim_extraction.py` logs `DROP span-mismatch | claim=%r | span=%r`
  — claim text and spans are derived from the user's highlighted text (NFR-12 spirit).
- **v2 response:** logs never contain highlighted text, claim text, spans, queries, or page
  content — only IDs, hashes, lengths, counts, enums (§16.1). Queries and claim text appear
  only in the SSE stream and response returned to the same user. `LOG-01` test scans
  captured logs during an integration run for the input text.

### L-38 Cache key ignored configuration; TTL rules incomplete
- **Evidence:** `app/cache.py` keyed only on text+URL (prompt changes served stale verdicts
  for 4 h); HISTORICAL 24 h TTL specced but never built; negative outcomes recomputed (audit
  W5 row 2, roadmap 1.7).
- **v2 response:** key = sha256(normalized text | source host | settings fingerprint incl.
  `PROMPT_VERSION` and model IDs); 24 h TTL when all claims are HISTORICAL; `no_claims` /
  `language_not_supported` cached for `CACHE_NEGATIVE_TTL_S` (§14.6).

### L-39 Idempotency-Key never deduplicated anything
- **Evidence:** audit W6: the client always sends a fresh UUID.
- **v2 response:** dropped from the contract; the header is accepted and ignored (§14.1).

### L-40 Documentation rot and unversioned prompts
- **Evidence:** audit §1.2–1.3: README described the pre-Option-2 architecture; ten
  spec-vs-code drifts; the judge prompt was the de facto label spec, unversioned.
- **v2 response:** `DESIGN.md` has an amendment log (§0); `prompts/versions.py::PROMPT_VERSION`
  is logged per request, part of the cache key, returned in `VerificationResult`, and recorded
  in every eval run.

### L-41 Transparency the UI never showed
- **Evidence:** audit §5.2 P2/P3: `verdict_rule` (rule second opinion) and `arbiter_note`
  computed but hidden.
- **v2 response:** `rule_agrees`, `advisory_verdict`, `verdict_basis`, `context`, conflict
  adjudication and the full agent trace are first-class response fields rendered by the
  extension (§17).

### L-42 Deployment gotchas
- **Evidence:** commits `2dcf25c` (uvicorn must bind `$PORT` for Render health checks) and
  `ed77671` (startup validation rejected `LLM_PROVIDER=groq`).
- **v2 response:** Dockerfile CMD binds `${PORT:-8000}`; config validation is table-driven
  per provider kind with a unit test per kind (`UT-CFG-02..05`).

### L-43 Spec's "Tools (≤4) per agent" was fiction
- **Evidence:** audit W6: v1 agents were plain functions.
- **v2 response:** tools are real, typed, budgeted, and traced (§6–§8). Deterministic facts
  that must never be skipped are **injected into agent inputs**, not offered as optional tools
  (see DESIGN §3, decision D-4).

### L-44 UNVERIFIABLE had three meanings
- **Evidence:** audit C1: not checkable / insufficient evidence / system failure; frontend
  reverse-engineered them (`extension/sidebar/lib/analysisNarrative.ts`).
- **v2 response:** `verdict_basis` field on every verdict (§7.4), set by the judge, the floor,
  the fast path, or the failure path.

---

## 7. Lesson → design index

| Lesson | DESIGN.md section(s) | Test IDs |
|---|---|---|
| L-01, L-06 | §13.3 snapshots, §13.4 N-run | EV-03..EV-06 |
| L-02 | §13.5 report | EV-07 |
| L-03 | §13.7 contamination | EV-02 |
| L-04, L-07 | §13.6 compare | EV-08 |
| L-08 | §10.4, §12.5 | UT-VR-01..08 |
| L-09 | §9 MISLEADING design | UT-ANA-04..07, UT-JDG-04..07, UT-MET-08 |
| L-10 | §8.6 judge | UT-JDG-08 |
| L-11 | §8.2, §11.3, §12.6 | UT-RES-03..05, UT-SEL-03 |
| L-12 | §12.4 | UT-MET-01..05 |
| L-16, L-17 | §10 failure matrix | IT-ORC-05..12 |
| L-18 | §6.6, §15 | UT-RT-10, UT-RES-07 |
| L-21, L-22 | §8.1, §8.3, §11.2 | UT-EXT-03..05, UT-ANA-02, UT-TL-03 |
| L-25, L-26 | §5.6, §6.4 | UT-RT-08, UT-PRV-09 |
| L-31 | §12.1 | UT-DOM-03 |
| L-35..L-39 | §14 | CT-01..CT-14 |
| L-37 | §16.1 | LOG-01 |
