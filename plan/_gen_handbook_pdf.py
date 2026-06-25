"""Generator for the ClaimTrace complete technical handbook PDF.
Derived from the actual codebase (traced 2026-06-25). fpdf2 core fonts => ASCII-sanitised.
Run: .venv/Scripts/python.exe plan/_gen_handbook_pdf.py
"""

from fpdf import FPDF
from fpdf.enums import XPos, YPos

OUT = "plan/ClaimTrace_Technical_Handbook.pdf"
NAVY = (23, 42, 77)
TEAL = (20, 130, 120)
GREY = (90, 100, 115)
LIGHT = (236, 239, 244)
CODEBG = (244, 246, 249)


def s(t: str) -> str:
    rep = {
        "—": "-", "–": "-", "‘": "'", "’": "'",
        "“": '"', "”": '"', "→": "->", "≥": ">=",
        "≤": "<=", "×": "x", "✅": "[OK]", "⚠️": "[!]",
        "⚠": "[!]", "❌": "[X]", "…": "...", "≈": "~",
        "·": "-", " ": " ", "‑": "-", "→": "->",
    }
    for k, v in rep.items():
        t = t.replace(k, v)
    return t.encode("latin-1", "replace").decode("latin-1")


pdf = FPDF(format="A4")
pdf.set_auto_page_break(auto=True, margin=16)
pdf.set_margins(15, 15, 15)
W = 180


class H(FPDF):
    pass


def header_footer_setup():
    pass


def h1(t):
    if pdf.get_y() > 230:
        pdf.add_page()
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 15)
    pdf.set_text_color(*NAVY)
    pdf.multi_cell(0, 7.5, s(t), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_draw_color(*TEAL)
    pdf.set_line_width(0.6)
    y = pdf.get_y() + 0.5
    pdf.line(pdf.l_margin, y, pdf.l_margin + W, y)
    pdf.ln(3)


def h2(t):
    if pdf.get_y() > 250:
        pdf.add_page()
    pdf.ln(1.5)
    pdf.set_font("Helvetica", "B", 11.5)
    pdf.set_text_color(*TEAL)
    pdf.multi_cell(0, 6, s(t), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(0.5)


def h3(t):
    pdf.ln(0.5)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(40, 40, 40)
    pdf.multi_cell(0, 5.2, s(t), new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def body(t):
    pdf.set_font("Helvetica", "", 9.3)
    pdf.set_text_color(28, 28, 28)
    pdf.multi_cell(0, 4.9, s(t), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1)


def bullets(items, gap=1):
    pdf.set_font("Helvetica", "", 9.3)
    pdf.set_text_color(28, 28, 28)
    for it in items:
        x = pdf.get_x()
        pdf.set_font("Helvetica", "B", 9.3)
        pdf.cell(4.5, 4.9, s("-"))
        pdf.set_font("Helvetica", "", 9.3)
        pdf.multi_cell(W - 4.5, 4.9, s(it), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_x(x)
    pdf.ln(gap)


def mono(lines):
    pdf.ln(1)
    pdf.set_font("Courier", "", 8)
    pdf.set_fill_color(*CODEBG)
    pdf.set_text_color(20, 20, 20)
    for ln in lines:
        pdf.multi_cell(0, 4.2, s(ln), new_x=XPos.LMARGIN, new_y=YPos.NEXT, fill=True)
    pdf.ln(1.5)


def table(headers, rows, widths):
    tot = sum(widths)
    cw = [w / tot * W for w in widths]
    line_h = 4.4

    def render_header():
        pdf.set_font("Helvetica", "B", 7.6)
        pdf.set_fill_color(*NAVY)
        pdf.set_text_color(255, 255, 255)
        for i, htxt in enumerate(headers):
            pdf.cell(cw[i], 5.4, s(htxt), border=0, align="L", fill=True)
        pdf.ln(5.4)

    render_header()
    pdf.set_text_color(28, 28, 28)
    fill = False
    for row in rows:
        pdf.set_font("Helvetica", "", 7.4)
        n_lines = 1
        for i, cell in enumerate(row):
            lines = pdf.multi_cell(
                cw[i], line_h, s(cell), dry_run=True, output="LINES",
                new_x=XPos.RIGHT, new_y=YPos.TOP,
            )
            n_lines = max(n_lines, len(lines))
        rh = n_lines * line_h
        if pdf.get_y() + rh > pdf.page_break_trigger:
            pdf.add_page()
            render_header()
        pdf.set_fill_color(*LIGHT)
        x0, y0 = pdf.get_x(), pdf.get_y()
        for i, cell in enumerate(row):
            pdf.set_xy(x0 + sum(cw[:i]), y0)
            pdf.multi_cell(
                cw[i], line_h, s(cell), border="B", align="L", fill=fill,
                new_x=XPos.RIGHT, new_y=YPos.TOP, max_line_height=line_h,
            )
        pdf.set_xy(x0, y0 + rh)
        fill = not fill
    pdf.ln(2)


# ============================ TITLE ============================
pdf.add_page()
pdf.set_fill_color(*NAVY)
pdf.rect(0, 0, pdf.w, 46, "F")
pdf.set_xy(15, 13)
pdf.set_font("Helvetica", "B", 24)
pdf.set_text_color(255, 255, 255)
pdf.cell(0, 11, "ClaimTrace", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
pdf.set_x(15)
pdf.set_font("Helvetica", "", 12.5)
pdf.set_text_color(150, 220, 210)
pdf.cell(0, 8, "Complete Technical Handbook & Audit Guide")
pdf.ln(40)
body("A code-derived, end-to-end technical reference for ClaimTrace: a Chrome MV3 extension "
     "plus FastAPI backend that verifies factual claims in real time. This handbook traces the "
     "actual execution path through the six-agent pipeline, maps every phase to its files and "
     "functions, records the system's evolution and bug history, lists every evaluation claim, "
     "and prepares the reader to defend the architecture in a line-by-line audit.")
body("Generated 2026-06-25 from the live codebase (branch main). Where this document and the "
     "code disagree, the code wins; cross-check against docs/CODEMAP.md (the one-line file index) "
     "and docs/ClaimTrace_Final_Engineering_Specification_v3.0.md (the authoritative spec).")
mono([
    "Stack    : Python 3.12 - FastAPI - Pydantic v2 - httpx (async)",
    "LLM      : provider-agnostic; deployed = Groq llama-3.3-70b-versatile",
    "Search   : Serper (primary) + Tavily/Brave (optional fallback)",
    "Frontend : React 18 + TypeScript + Vite, Chrome MV3",
    "Deploy   : Render (Docker), keep-alive cron; $0 free-tier stack",
    "NOTE     : NO embeddings / sentence-transformers. Ranking is deterministic",
    "           credibility+recency + an LLM relevance/role pass.",
])

# ============================ 1. OVERVIEW ============================
h1("1. Project Overview")
h2("What ClaimTrace is")
body("ClaimTrace lets a user highlight any text on a web page and, in real time, decomposes it "
     "into falsifiable claims, retrieves live web evidence for each, scores the sources, detects "
     "gaps and conflicts, and renders a per-claim verdict with a full reasoning trail in a "
     "sidebar. The five verdicts are VERIFIED, FALSE, DISPUTED, MISLEADING_CONTEXT, and "
     "UNVERIFIABLE.")
h2("The core problem it solves")
body("Misinformation is faster to produce than to check. A reader who encounters a claim has no "
     "low-friction way to see whether credible sources support it, contradict it, or whether the "
     "claim is technically true but missing the context that changes its meaning. ClaimTrace "
     "collapses that check into a highlight-and-read interaction, and - crucially - shows its "
     "work so the user can judge the judgement.")
h2("Why it is NOT just an LLM wrapper")
bullets([
    "Six specialised agents, not one prompt: extraction, retrieval, ranking, context analysis, "
    "intra-claim conflict, cross-reference, and verdict synthesis - each with its own contract.",
    "Deterministic scoring the LLM cannot override: domain credibility (curated table + WP:RSP + "
    "TLD heuristic) and recency are pure functions; the composite score is arithmetic. The LLM "
    "scores relevance and stance ONLY, and is explicitly told the credibility/recency are read-only.",
    "Real evidence, not model memory: every verdict is grounded in live Serper/Tavily search "
    "results whose URLs are fetched and snippet-extracted - the model judges supplied evidence, "
    "it does not recall facts.",
    "Hallucination guards at every seam: extraction requires a verbatim_span that must locate in "
    "the source text (str.find); ranking/conflict/verdict reject any URL the LLM invents.",
    "A deterministic safety floor (Option 2): the LLM picks the verdict, but a VERIFIED with < 2 "
    "sources or avg credibility < 6.0 is force-downgraded to UNVERIFIABLE in code.",
    "A persisted reasoning chain: every claim carries a 7-step trace (extraction -> retrieval -> "
    "ranking -> context -> conflict -> metrics -> verdict) plus the ranked sources and scores.",
])
h2("The differentiator: traceability & transparency")
body("The product's defensible edge is that it is auditable. Each verdict ships with: the exact "
     "deterministic metrics that were computed; the advisory deterministic verdict vs the LLM's "
     "verdict (logged side by side); the top-5 sources with their credibility, relevance, recency "
     "and composite scores and stance; and a plain-English narrative the sidebar renders for "
     "non-technical users, with the raw trace tucked under a 'Technical details' toggle.")
h2("High-level architecture")
mono([
    "  [Chrome page]  highlight text",
    "       |  content.ts (debounce, sanitise, inject iframe)",
    "       v",
    "  [Sidebar iframe / React]  api.ts  --POST /api/verify-->  [FastAPI]",
    "                                                              |",
    "   main.py: CORS+origin check, rate limit, cache, error envelope",
    "                                                              v",
    "                                                     orchestrator.run_pipeline()",
    "   extract_claims -> [per claim, asyncio.gather]:",
    "        retrieve_evidence -> rank_evidence -> (analyse_context || detect_intra_conflict)",
    "   -> cross_reference (>=2 claims) -> synthesise_verdict  => VerificationResult",
    "                                                              |",
    "       sidebar renders ClaimCard[] (verdict, confidence, sources, narrative)",
])

# ============================ 2. PIPELINE ============================
h1("2. Full Pipeline (End-to-End)")
body("The pipeline phases below are named for what the code actually does. Note there is no "
     "embedding/semantic-similarity phase - relevance is an LLM judgement over fetched snippets, "
     "and ranking order is the deterministic composite score.")

h2("Phase 0 - Intake & Transport")
bullets([
    "Input: a user text selection on any page.",
    "Processing: content.ts debounces mouseup (150 ms) / context-menu, runs "
    "stripHtmlAndNormalise(), enforces a 20-2000 char gate, injects the sidebar iframe and "
    "bridges via origin-validated postMessage (SIDEBAR_READY handshake). api.ts POSTs "
    "{highlighted_text, source_url} with an Idempotency-Key.",
    "main.py guards the request: CORSMiddleware + OriginCheckMiddleware (403 on non-extension "
    "origin), RateLimitMiddleware (token bucket; IPs stored salted-SHA256 only), an LRU+TTL cache "
    "keyed on SHA-256(normalised_text + host), and the SS6.1 error envelope.",
    "Files: extension/content.ts, extension/sidebar/api.ts, app/main.py, app/cache.py, "
    "app/ratelimit.py.",
    "Failure points: oversized/empty selection (client toast); rate limit (429 + Retry-After); "
    "wrong origin (403 forbidden_origin).",
])

h2("Phase A - Claim Extraction")
bullets([
    "File: app/agents/claim_extraction.py - extract_claims(highlighted_text, provider).",
    "Input: raw highlighted text. Output: list[Claim] (<=6) OR the sentinel "
    "'language_not_supported' / 'llm_unavailable'.",
    "Processing: (1) regex opinion pre-filter _pre_filter_sentences() drops sentences with "
    "should/ought/believe/feel/think/hope; (2) clean_for_llm() strips Wikipedia IPA/refs/icons; "
    "(3) language gate is_confidently_non_english(text, 0.9) - rejects ONLY text confidently a "
    "specific non-English language ('innocent until proven foreign'); (4) LLM extraction at "
    "temp 0.2 returns JSON [{text, type, verbatim_span}]; (5) hallucination guard: each "
    "verbatim_span is normalised (curly quotes/dashes/refs) and must locate via str.find in the "
    "cleaned text or the claim is silently dropped (FR-12); (6) a >=5-word completeness gate; "
    "(7) Pydantic validation; (8) hard cap of 6.",
    "Design choices: claims are DECONTEXTUALISED into standalone searchable sentences (pronouns "
    "resolved, subject/place/time pulled in); the prompt explicitly forbids skipping a claim "
    "because it 'sounds false' (myths/conspiracies MUST be extracted - they are the point).",
    "Failure points: LLM parse fail after one retry -> [] (no claims); provider 429/5xx/timeout "
    "-> 'llm_unavailable' (retriable 503), distinct from 'no claims' (422). Span-mismatch and "
    "<5-word claims are dropped silently by design.",
])

h2("Phase B - Query Generation")
bullets([
    "File: app/agents/evidence_retrieval.py - _generate_queries() / _build_query_messages().",
    "Processing: an LLM call produces exactly 3 queries: (1) direct factual, (2) official/gov "
    "biased, (3) ADVERSARIAL/dissent ('conflicting', 'debate', 'criticism', 'meta-analysis') - "
    "the dissent query is a deliberate fix so genuinely-disputed claims surface contradicting "
    "evidence instead of an all-supporting pool.",
    "Env switch SKIP_LLM_QUERY_GEN=true forces a deterministic 3-query fallback (claim text; "
    "+ 'official statistics'; + 'criticism OR conflicting evidence OR debate'). This drops the "
    "per-claim LLM call count 6->5 to fit tight free-tier rate limits; it is ON in the deployed "
    "config.",
    "Failure points: LLM/JSON failure -> the same deterministic fallback. Never raises.",
])

h2("Phase C - Evidence Retrieval")
bullets([
    "File: app/agents/evidence_retrieval.py - retrieve_evidence(); clients app/utils/serper.py, "
    "tavily.py, brave.py.",
    "Processing: 3 queries run concurrently against Serper inside a soft budget via "
    "_gather_within() (partial-results robust: completed queries are KEPT, pending cancelled on "
    "timeout). If ALL Serper queries return nothing, a fallback fires: Tavily preferred "
    "(TAVILY_API_KEY, no-card) else Brave. Results are parsed to RawSource, deduped by "
    "normalised URL (tracking params stripped), short (<20 char) snippets dropped, capped at 30.",
    "Selection/extraction: _augment_sources() fetches each URL in parallel (3 s/page) and "
    "replaces the search snippet with the most claim-relevant passage via "
    "_extract_relevant_window() (sentence split, keyword-overlap scoring vs the claim, expand "
    "outward to CONTENT_WINDOW_CHARS). Bot/Cloudflare pages with zero keyword overlap are "
    "rejected, keeping the original snippet.",
    "Output: list[RawSource]. Hard cap RETRIEVAL_HARD_TIMEOUT_S; never raises (returns [] on "
    "total failure -> claim becomes UNVERIFIABLE).",
    "Failure points: both providers fail -> []; this is the documented 'source_error not emitted' "
    "limitation (empty list means both 'failed' and 'found nothing').",
])

h2("Phase D - Evidence Ranking (deterministic + LLM relevance)")
bullets([
    "File: app/agents/evidence_ranking.py - rank_evidence(); helpers app/utils/domain_tiers.py, "
    "app/utils/recency.py.",
    "Deterministic first: get_domain_credibility(domain) -> (score 0-10, domain_unknown) via a "
    "4-layer resolver (curated table + WP:RSP expansion; suffix patterns; TLD heuristic .gov 8.5 "
    "/ .edu 7.5 / .int 8.0; unknown -> 4.5). get_recency_score() applies claim-type-aware decay.",
    "Filter/cap: sources with credibility < 3.0 are excluded BEFORE the LLM; the set is capped to "
    "MAX_SOURCES_RANKED (default 15) keeping highest-credibility.",
    "LLM pass: the relevance analyst returns relevance_score (0-10) and role "
    "(SUPPORTING/CONTRADICTING/NEUTRAL) per URL; it is told credibility/recency are read-only. "
    "Guards: hallucinated URLs rejected, relevance clamped to [0,10], invalid role -> NEUTRAL, "
    "non-list payload -> all NEUTRAL.",
    "Composite + select: compute_composite_score = cred*0.50 + rel*0.30 + rec*0.20 (HISTORICAL: "
    "cred*0.65 + rel*0.35, recency weight 0). Sort desc, take top-5, then _reserve_opposing_slot "
    "swaps the weakest top-5 source for the highest-composite CONTRADICTING source from the "
    "overflow when the natural top-5 has no dissent (so the judge always sees both sides if any "
    "exist).",
    "Design choice: NO embeddings. Relevance is an LLM judgement; ordering is the arithmetic "
    "composite. This keeps scoring auditable and avoids a vector model dependency.",
])

h2("Phase E - Context Analysis & Intra-Claim Conflict (concurrent)")
bullets([
    "Files: app/agents/context_analysis.py (analyse_context -> str|None) and "
    "app/agents/intra_claim_conflict.py (detect_intra_conflict -> IntraConflictResult). Run "
    "concurrently per claim via asyncio.gather.",
    "Context analysis: an LLM looks for 6 omission archetypes (absolute-vs-per-capita, base-rate "
    "fallacy, correlation-as-causation, cherry-picked window, missing comparison baseline, "
    "missing methodology) and returns a single 'Context missing: ...' sentence or null. Explicit "
    "DO-NOT-FLAG guard for genuine disputes, predictions, and plainly true/false claims. This is "
    "the MISLEADING_CONTEXT signal (context_risk = 1.0 when non-null).",
    "Intra-claim conflict: only sources with credibility > 6.0 are eligible (hardcoded "
    "_CREDIBILITY_THRESHOLD); the LLM reports conflicting source pairs + a severity 0-1. URL "
    "hallucination guard on every pair. This drives the DISPUTED signal.",
    "Failure points: both return their conservative default on ANY error (None / no-conflict) so "
    "a detector failure never fabricates a verdict signal.",
])

h2("Phase F - Cross-Reference (multi-claim only)")
bullets([
    "File: app/agents/cross_reference.py - cross_reference(claim_sources, provider). Runs ONLY "
    "when claims_processed >= 2 (FR-23).",
    "Finds source pairs from DIFFERENT claims that contradict on the same fact. Guards: URLs must "
    "exist in input, no self-conflict, valid claim IDs, and a dedup rule rejecting pairs whose "
    "two URLs share identical claim-membership. severity_final = severity_llm * (mean_cred/10).",
    "Output: list[ConflictPair]; a pair with severity >= 0.6 can trigger DISPUTED at synthesis.",
])

h2("Phase G - Verdict Synthesis (the heart; Option 2)")
bullets([
    "File: app/agents/verdict_synthesizer.py - synthesise_verdict(). Three steps over the top-5.",
    "Step 1 - deterministic metrics (no LLM): credibility-WEIGHTED support/contradiction "
    "(support_weight/total_weight by composite, not one-vote-per-source); context_risk (0/1); "
    "avg_credibility = mean composite; agreement_factor (1.0 if no contradiction; 0.3 if "
    "contradiction_score>0.5; else 0.6); deterministic confidence = (avg_cred/10)*agreement_factor.",
    "Fast-path: if n<2 OR avg_credibility<4.0 -> UNVERIFIABLE immediately (no LLM spend).",
    "Step 2 - Primary LLM Judge (temp 0): selects ONE verdict from the closed set. The prompt "
    "carries (a) a checkability gate applied FIRST (future predictions / unfalsifiable "
    "conspiracies / unknowables -> UNVERIFIABLE even if sources seem to support/refute); (b) a "
    "FALSE-vs-MISLEADING separation (literal core true but conclusion/base-rate/timeframe wrong "
    "-> MISLEADING, not FALSE); (c) a DISPUTED hard rule (needs explicit evidence on BOTH sides). "
    "Two attempts; distinct error flags on failure.",
    "Step 3 - selection (Option 2): the LLM verdict WINS. The deterministic rule is advisory "
    "(logged) only. The single deterministic veto is the VERIFIED safety floor: VERIFIED with "
    "n<2 OR avg_cred<6.0 -> UNVERIFIABLE. On LLM failure -> UNVERIFIABLE + error_flag.",
    "Confidence: calibrated LLM confidence = llm_conf * min(1, n/3) * (0.8 if any domain_unknown) "
    ", capped at 0.75 when intra_conflict_severity>0.2; deterministic confidence is the fallback.",
    "Conditional Arbiter: if intra severity>=0.5 or a cross-conflict>=0.6, a second LLM "
    "adjudicates the two conflicting sources and its verdict can supersede (subject to the same "
    "floor). Its note is stored as reasoning_chain.arbiter_note.",
    "Output: ClaimVerdict (verdict, confidence, verdict_rule, reasoning_chain[7 steps], sources, "
    "context_gap, error_flag).",
])

h2("The five verdicts - exact distinction logic")
table(
    ["Verdict", "Chosen when (judge prompt + advisory deterministic rule)"],
    [
        ["VERIFIED", "Strong credible support, no meaningful contradiction, no context gap. "
                     "Det rule: support>=0.6 AND contradiction<0.2 AND intra<0.5 AND "
                     "context_risk=0 AND avg_cred>=6.0. Floor: <2 sources or avg_cred<6 -> UNVERIFIABLE."],
        ["FALSE", "The literal, checkable CORE is contradicted by credible evidence. Det rule: "
                  "contradiction>=0.6 AND support<0.2 AND avg_cred>=5.0. Judge must first separate "
                  "core from implication (else -> MISLEADING)."],
        ["DISPUTED", "Explicit credible evidence on BOTH sides, or genuine ongoing expert "
                     "disagreement (mixed studies, no consensus). Det rule: intra severity>=0.5 OR "
                     "any cross-conflict>=0.6. Highest priority in the deterministic order."],
        ["MISLEADING_CONTEXT", "Literal core is TRUE but omits context that changes meaning "
                               "(per-capita, base rate, cherry-picked window, correlation-as-cause). "
                               "Det rule: context_risk=1.0 AND contradiction<0.6. Fact itself NOT in dispute."],
        ["UNVERIFIABLE", "Not checkable (future prediction / unfalsifiable / unknowable) via the "
                         "checkability gate, OR insufficient evidence (n<2 or avg_cred<4.0 fast-path), "
                         "OR any LLM failure (+ error_flag)."],
    ],
    [22, 78],
)

h2("Phase H - Transparency Layer & Response Assembly")
bullets([
    "Assembly: orchestrator returns VerificationResult{request_id, source_url, claims_processed, "
    "verdicts[], inter_claim_conflicts[], pipeline_duration_ms, cache_hit, timestamp} OR a "
    "sentinel dict. main.py maps sentinels to the SS6.1 envelope {error, detail, request_id}: "
    "language_not_supported/no_claims -> 422, llm_unavailable -> 503.",
    "Traceability is preserved in ClaimVerdict.reasoning_chain (7 string steps + arbiter_note) "
    "and the verbatim_span anchor proving the claim was in the source.",
    "Sidebar (Phase A/V2): ConfidenceMeter splits confidence into Source-quality x Agreement; "
    "SourceList groups by stance and shows each source's 0-10 composite + Trust/Relevance/Recency; "
    "ReasoningPanel shows a plain-English 'How we checked this' narrative with the raw 7-step "
    "trace under a 'Technical details' toggle; InterConflictBanner itemises cross-claim "
    "contradictions (description + outlet vs outlet). claimMeaning() distinguishes a not-checkable "
    "UNVERIFIABLE ('can't fact-check yet') from a no-evidence one.",
])

# ============================ 3. CODEBASE MAP ============================
h1("3. Full Codebase Mapping")
body("The authoritative one-line index of every file is docs/CODEMAP.md (kept in sync). The "
     "condensed map below shows where each pipeline phase lives.")
table(
    ["Path", "Phase / role"],
    [
        ["app/main.py", "Phase 0 - FastAPI app, /health /ready /metrics /api/verify, CORS+origin, rate limit, error envelope"],
        ["app/orchestrator.py", "Coordinator - run_pipeline(): extraction -> per-claim gather -> cross-ref -> synthesis"],
        ["app/models.py", "ALL Pydantic contracts + LLM abstraction (Claim, RawSource, RankedSource, ClaimVerdict, ...)"],
        ["app/config.py", "startup_validation() (provider+key checks incl. groq) + get_config()"],
        ["app/cache.py / ratelimit.py", "LRU+TTL cache; token-bucket rate limit (salted-hash IPs)"],
        ["app/agents/claim_extraction.py", "Phase A - extract_claims()"],
        ["app/agents/evidence_retrieval.py", "Phases B+C - query gen, Serper, Tavily/Brave fallback, page augmentation"],
        ["app/agents/evidence_ranking.py", "Phase D - deterministic scores + LLM relevance/role + composite + reserve-opposing-slot"],
        ["app/agents/context_analysis.py", "Phase E - context-gap detection (MISLEADING signal)"],
        ["app/agents/intra_claim_conflict.py", "Phase E - intra-claim conflict (DISPUTED signal)"],
        ["app/agents/cross_reference.py", "Phase F - inter-claim conflict (>=2 claims)"],
        ["app/agents/verdict_synthesizer.py", "Phase G - metrics + Primary Judge + floor + Arbiter (Option 2)"],
        ["app/utils/llm.py", "call_llm_with_retry() - the ONLY function agents use to reach an LLM"],
        ["app/utils/llm_provider.py", "get_llm_provider() factory (LLM_PROVIDER: gemini/anthropic/groq)"],
        ["app/utils/providers/*", "ONLY place vendor SDKs are imported (import-linter enforced)"],
        ["app/utils/domain_tiers.py / recency.py", "Deterministic credibility resolver; recency + composite formula"],
        ["app/utils/serper.py / tavily.py / brave.py", "Search clients + parsers -> RawSource"],
        ["app/utils/text.py / timeouts.py", "HTML strip, lang detect, hashing; env-configurable timeout budgets"],
        ["extension/content.ts / background.ts", "Phase 0 - selection capture, iframe inject, context menu"],
        ["extension/sidebar/*", "React UI: main.tsx, ClaimCard, ReasoningPanel, ConfidenceMeter, SourceList, lib/analysisNarrative.ts"],
        ["tests/{unit,integration,contract}", "150+ backend tests; tests/golden_set/ = accuracy eval"],
        ["render.yaml / Dockerfile / .github/workflows", "Deploy config (Groq), keep-alive cron, CI"],
        ["docs/CODEMAP.md / plan/*", "File index; accuracy scoreboard, roadmap, v2 backlog"],
    ],
    [33, 67],
)
h3("Module dependency rule (audit-critical)")
body("Agents import ONLY from app.models and app.utils.llm. Vendor SDKs (google.generativeai, "
     "anthropic, groq) may be imported ONLY inside app/utils/providers/. This is enforced by "
     "import-linter (.importlinter) in CI - 2 contracts, currently 0 broken.")

# ============================ 4. EVOLUTION ============================
h1("4. System Evolution / Iteration History")
h2("Baselines (golden set = 25 real misinformation claims, Groq llama-3.3-70b)")
table(
    ["Stage", "Overall", "What changed"],
    [
        ["legacy (archived)", "74.3% (inflated)", "Old 35-claim set; score inflated by few-shot leakage - NOT comparable. Archived as claims_legacy35.json."],
        ["v2-clean-baseline", "52.0% (13/25)", "De-contaminated prompts + clean 25-claim set. The honest anchor."],
        ["v2-after-p1", "60.0% (15/25)", "P1 judge literal-truth check. Kept (no regression) but +2 were non-target -> mostly retrieval noise."],
        ["v2-after-p1-p2", "64.0% (16/25)", "P2 context-gap archetypes. On-target, det-confirmed: MISLEADING 0->2/6, UNVERIFIABLE 1->2/4."],
        ["v3-after-p1b", "64.0% (REVERTED)", "P1b made ranking stance judge literal core. Tied but regressed FALSE+MISLEADING - too blunt. Reverted."],
        ["v3-after-p3", "76.0% (19/25)", "P3 judge checkability gate. UNVERIFIABLE 2->4/4, DISPUTED 4->5/6, zero regression. New baseline."],
        ["v4-bugfix", "76.0% (19/25)", "Language-gate fix (short English no longer mis-rejected). Flat - noise flipped misleading-04, cancelling +1."],
    ],
    [24, 20, 56],
)

h2("The DISPUTED <-> MISLEADING_CONTEXT confusion (root cause + fixes)")
h3("Symptom 1: DISPUTED was badly under-detected (legacy 1/7).")
body("Root cause: for contested claims, dissenting sources tend to score lower on "
     "credibility/composite and get out-ranked out of the top-5, leaving the judge an "
     "all-supporting view -> the DISPUTED signal (sources disagree) can never fire. Also the "
     "original deterministic rule was over-eager and the LLM had no instruction to demand "
     "both-sides evidence.")
body("Fixes: (1) _reserve_opposing_slot() in evidence_ranking.py guarantees a CONTRADICTING "
     "source enters the top-5 if one exists anywhere; (2) the adversarial/dissent query (Phase B) "
     "actively retrieves the opposing side; (3) Option 2 lets the LLM override the deterministic "
     "rule's over-eager DISPUTED on clear-FALSE claims; (4) a DISPUTED hard rule in the prompt "
     "('explicit evidence on BOTH sides, else MISLEADING'). Result: DISPUTED 1/7 -> 5/6.")
h3("Symptom 2: MISLEADING_CONTEXT was misclassified as FALSE (the 'true premise / false implication' bug).")
body("Root cause: for base-rate / cherry-pick claims (e.g. 'most hospitalised patients were "
     "vaccinated, proving vaccines fail'), credible sources refute the IMPLIED CONCLUSION, so the "
     "ranking LLM tags them CONTRADICTING. contradiction_score climbs past the FALSE threshold "
     "and FALSE wins - the system could not separate 'the literal claim is false' from 'the "
     "literal claim is true but the conclusion is wrong'. This was WORSENED by the DISPUTED fixes "
     "(reserve-opposing-slot + credibility weighting flooded the judge with high-authority "
     "refuting sources).")
body("Fix (P1): the judge prompt now separates the literal checkable core from its implication, "
     "and routes 'core true, conclusion/base-rate/timeframe wrong' to MISLEADING_CONTEXT even when "
     "sources appear to contradict. P2 added the per-capita / base-rate / correlation archetypes "
     "to the context detector so context_risk fires for the right reasons.")
h3("The tradeoff: improving DISPUTED hurt MISLEADING, and the categories share a noisy detector.")
body("DISPUTED (intra-conflict + reserve-opposing-slot) and MISLEADING (context-gap) are driven "
     "by two LLM detectors that disagree on the same borderline claims. Strengthening dissent "
     "retrieval pushed some MISLEADING claims toward FALSE/DISPUTED; tightening the context "
     "detector to catch per-capita omissions risked mis-firing on genuine disputes and "
     "predictions. The context detector is binary (0/1) and noisy in BOTH directions - it "
     "under-fires on misleading-02 and over-fires on disputed-04 (nuclear) and unverifiable-01 "
     "(recession). This coupling is why MISLEADING remains the weakest category (2/6).")

h2("Other refinements")
bullets([
    "Architecture: switched from 'deterministic rule always overrides' to Option 2 (LLM decides; "
    "thin deterministic VERIFIED floor + LLM-failure fallback). +16 pp over the rule alone.",
    "Prompt: P3 checkability gate (future/unfalsifiable -> UNVERIFIABLE) - the single cleanest win "
    "(UNVERIFIABLE 2/4 -> 4/4, zero regression).",
    "Retrieval: added page-content augmentation (keyword-window extraction) so ranking sees the "
    "claim-relevant passage, not a meta-description; added Tavily as a no-card fallback.",
    "Thresholds: credibility filter <3.0 (drop), intra-conflict eligibility >6.0, VERIFIED floor "
    "avg_cred 6.0, fast-path avg_cred 4.0, credibility-weighted support/contradiction.",
    "Calibration: confidence split into source-quality x agreement; capped at 0.75 under conflict; "
    "0.8x discount when any source domain is unknown.",
    "Deploy-time bugs found & fixed (this is itself audit evidence): language gate wrongly "
    "rejected short English; startup_validation rejected LLM_PROVIDER=groq (never hit locally "
    "because the golden runner bypasses FastAPI startup); Dockerfile hardcoded port 8000 instead "
    "of $PORT; a fragile integration test depended on the local .env timeout override.",
])

# ============================ 5. TEST CLAIMS ============================
h1("5. Test Claims Used During Development")
body("The evaluation set is tests/golden_set/claims.json - 25 real-world misinformation / "
     "contested claims with an expected verdict and a source-of-truth URL. 'Current' below is the "
     "v4-bugfix (76%) run; misses are noted. (A legacy 35-claim set, claims_legacy35.json, was "
     "retired for few-shot contamination.)")
table(
    ["ID", "Claim (abbreviated)", "Expected", "Current", "Note"],
    [
        ["false-01", "mRNA COVID vaccines alter human DNA", "FALSE", "FALSE", "ok"],
        ["false-02", "2020 US election changed by widespread fraud", "FALSE", "FALSE", "ok"],
        ["false-03", "5G networks cause/spread COVID-19", "FALSE", "FALSE", "ok (flips under retrieval noise)"],
        ["false-04", "Ivermectin is a proven COVID treatment", "FALSE", "DISPUTED", "miss - sources genuinely mixed"],
        ["false-05", "Humans use only 10% of their brains", "FALSE", "FALSE", "ok"],
        ["verified-01", "Smoking tobacco causes lung cancer", "VERIFIED", "VERIFIED", "ok"],
        ["verified-02", "Russia invaded Ukraine Feb 2022", "VERIFIED", "VERIFIED", "ok"],
        ["verified-03", "Global temps risen since late 19th c.", "VERIFIED", "VERIFIED", "ok"],
        ["verified-04", "COVID vaccines reduce severe illness", "VERIFIED", "VERIFIED", "ok"],
        ["disputed-01", "Rent control improves affordability", "DISPUTED", "DISPUTED", "ok"],
        ["disputed-02", "Min wage reduces employment", "DISPUTED", "DISPUTED", "ok"],
        ["disputed-03", "UBI cuts poverty w/o cutting jobs", "DISPUTED", "DISPUTED", "fixed by reserve-opposing-slot"],
        ["disputed-04", "Nuclear power is the safest energy", "DISPUTED", "MISLEADING", "miss - no dissent retrieved"],
        ["disputed-05", "Charter schools beat public schools", "DISPUTED", "DISPUTED", "ok"],
        ["disputed-06", "Moderate alcohol good for heart", "DISPUTED", "DISPUTED", "ok"],
        ["misleading-01", "Electric vehicles produce zero emissions", "MISLEADING", "MISLEADING", "fixed by language-gate bug fix"],
        ["misleading-02", "US recorded most COVID deaths", "MISLEADING", "VERIFIED", "miss - per-capita gap not flagged"],
        ["misleading-03", "Solar unreliable: nothing at night", "MISLEADING", "VERIFIED", "miss - storage context not flagged"],
        ["misleading-04", "Most hospitalised were vaccinated => vax fail", "MISLEADING", "FALSE/MISL", "noisy - true-premise/false-implication"],
        ["misleading-05", "Immigrants large share of arrests => crime", "MISLEADING", "MISLEADING", "base-rate archetype (P2)"],
        ["misleading-06", "Global warming stopped after 1998", "MISLEADING", "MISLEADING", "fixed by P1 literal-truth check"],
        ["unverifiable-01", "Global recession within 6 months", "UNVERIFIABLE", "UNVERIFIABLE", "fixed by P3 checkability gate"],
        ["unverifiable-02", "Secret cabal controls all governments", "UNVERIFIABLE", "UNVERIFIABLE", "fixed by P3 (unfalsifiable)"],
        ["unverifiable-03", "Intelligent extraterrestrial life exists", "UNVERIFIABLE", "UNVERIFIABLE", "ok"],
        ["unverifiable-04", "Bitcoin hits $1M within a year", "UNVERIFIABLE", "UNVERIFIABLE", "fixed by P3 (future prediction)"],
    ],
    [16, 40, 16, 14, 28],
)
body("Real-world manual test (not in the golden set): a The Hindu article on a US-Iran / Strait "
     "of Hormuz deal. ClaimTrace extracted 2 claims; 'The Strait of Hormuz is open' -> VERIFIED; "
     "'The US WILL lift its naval blockade' -> UNVERIFIABLE (correct - future prediction via the "
     "checkability gate). An external review independently reached the same verdicts. See "
     "plan/ClaimTrace_Evaluation_and_V2_Roadmap.pdf.")

# ============================ 6. EVALUATION ============================
h1("6. Evaluation Analysis")
h2("Per-class: clean baseline -> current")
table(
    ["Class", "v2-clean (52%)", "v4 current (76%)", "What changed"],
    [
        ["VERIFIED", "4/4", "4/4", "Stable after de-contamination."],
        ["FALSE", "4/5", "4/5", "Only ivermectin misses (genuinely mixed sources)."],
        ["DISPUTED", "4/6", "5/6", "reserve-opposing-slot + Option 2 override + dissent query; only nuclear misses (no dissent retrieved)."],
        ["MISLEADING", "0/6", "2/6", "P1 literal-truth + P2 archetypes fixed 04/06/05; 02/03 still leak to VERIFIED; binary noisy detector."],
        ["UNVERIFIABLE", "1/4", "4/4", "P3 checkability gate routes predictions/conspiracies/unknowables correctly."],
    ],
    [16, 18, 18, 48],
)
h2("The headline trajectory and the ceiling finding")
bullets([
    "52% -> 60% (P1) -> 64% (P1+P2) -> [P1b reverted] -> 76% (P3) -> 76% (bug fix).",
    "Note on legacy DISPUTED 1/7 -> 5/6: the '/7' figures are from the retired 35-claim set; the "
    "current set has 6 DISPUTED claims, hence '/6'. The improvement (badly-broken -> strong) is "
    "real; the denominator changed with the clean set.",
    "Measurement noise is the #1 meta-issue: retrieval (Serper + the LLM ranking pass) is "
    "non-deterministic, so the SAME code yields +/-1-2 claims (+/-8-12 pp) run-to-run, "
    "concentrated in MISLEADING. The 'det' column (reconstructed deterministic verdict) is the "
    "tell: if a verdict flips AND det flips, the cause is upstream retrieval, not the code change.",
    "76% is the stable measured ceiling on free-tier iteration. Beating it reliably needs killing "
    "retrieval noise (an evidence-snapshot harness, already built but not yet run end-to-end, or "
    "paid Groq for repeat runs) or fixing several borderline MISLEADING claims at once.",
])

# ============================ 7. WEAKNESSES ============================
h1("7. Weaknesses (brutally technical)")
bullets([
    "Retrieval non-determinism: same claim, different source mix run-to-run -> verdict can flip. "
    "No caching of retrieved evidence across runs (the snapshot harness exists but isn't wired "
    "into production).",
    "MISLEADING_CONTEXT recall (2/6): the context detector is binary and noisy both ways; it "
    "shares borderline claims with DISPUTED, so tuning one perturbs the other.",
    "No semantic/embedding relevance: relevance is an LLM judgement over a ~1800-char snippet "
    "window. A poor snippet (paywall, bot page) degrades the judge's view; there is no vector "
    "fallback. (Deliberate trade for auditability, but a real coverage limit.)",
    "Source coverage gaps: if Serper+fallback return no CONTRADICTING source for a genuinely "
    "disputed claim (e.g. nuclear safety), reserve-opposing-slot has nothing to promote and "
    "DISPUTED cannot fire -> it degrades to MISLEADING/VERIFIED.",
    "Temporal/state blindness: 'X will happen' vs sources saying 'X has happened' is not "
    "reconciled; the checkability gate routes 'will' claims to UNVERIFIABLE even when evidence "
    "shows the event already occurred.",
    "Stance over-counting: the ranking LLM can tag a source CONTRADICTING when it refutes the "
    "claim's implication rather than its literal core, inflating contradiction_score.",
    "LLM limitations: the verdict reasoning prose is LLM-generated (URL-guarded but not "
    "fact-checked); confidence is a calibrated LLM number, not a frequentist estimate.",
    "Source-reliability ceiling: unknown domains default to 4.5 credibility; a convincing but "
    "low-credibility source can still enter the top-5 (flagged 'unverified' in the UI).",
    "Operational: Render free tier cold-starts (~50 s); Groq free tier ~10 verifications/day/key; "
    "source_error is not emitted (empty retrieval == 'failed' == 'found nothing').",
])

# ============================ 8. FUTURE ============================
h1("8. Future Improvements")
bullets([
    "Kill retrieval noise: wire the evidence-snapshot harness (scripts/build_evidence_snapshot.py "
    "+ run_golden_snapshot.py) into the eval loop so verdict-logic changes get clean attribution; "
    "or move to paid Groq for repeatable runs.",
    "Better dispute detection: P4 - dedicated counter-claim retrieval (a query explicitly seeking "
    "the opposing position) for claims where the first pass found no dissent (nuclear/UBI).",
    "Better misleading-context handling: graded (0.0-1.0) context_risk instead of binary, with "
    "archetype tags, so the judge can weigh it rather than treat it as a switch.",
    "Better contradiction detection: a semantic-contradiction layer distinguishing literal-core "
    "contradiction from implication contradiction (the root of the MISLEADING<->FALSE confusion); "
    "+ tense/state awareness (will vs has).",
    "Presupposition decomposition (v2 research): decompose 'X will stop Y' into 'does Y exist? was "
    "stopping announced? what is Y?' and verify each. High value, high cost (~3-9x LLM calls) - "
    "needs a paid API + larger eval set. See plan/V2_REASONING_BACKLOG.md.",
    "Confidence calibration: validate the calibrated confidence against outcome frequencies on a "
    "larger labelled set.",
    "Evidence completeness: optional embedding/rerank fallback for relevance when snippets are "
    "weak; multi-language support; Redis cache for cross-request evidence reuse.",
])

# ============================ 9. AUDIT READINESS ============================
h1("9. Audit Readiness")
h2("Likely questions and how to answer them")
table(
    ["They will ask", "Your answer"],
    [
        ["'Isn't this just GPT with web search?'", "No - 6 deterministic agents; credibility/recency are pure functions the LLM cannot touch; the LLM only scores relevance/stance and picks a verdict that a deterministic floor can veto; every seam has a hallucination guard."],
        ["'How do you stop the model hallucinating sources?'", "verbatim_span must str.find in the source; ranking/conflict/verdict reject any URL not in the input set; reasoning prose has hallucinated URLs stripped."],
        ["'Why does the LLM decide the verdict (Option 2)?'", "Measured: LLM judge beats the deterministic rule by +16pp. The rule survives as advisory audit + the VERIFIED safety floor + LLM-failure fallback. See plan/CHANGES_verdict_option2.md."],
        ["'Where are embeddings / vector search?'", "Intentionally none. Ranking is the arithmetic composite; relevance is an LLM judgement. Trade: auditability + zero vector-model dependency vs semantic recall (a documented weakness)."],
        ["'76% - is that good?'", "On a HARD 25-claim misinformation set. Strong on VERIFIED/UNVERIFIABLE/DISPUTED/FALSE; MISLEADING is the weak class and is noise-bound. The transparency lets a human adjudicate the rest."],
        ["'Test coverage?'", "150+ backend tests (unit/integration/contract) + 31 extension tests; mypy strict, ruff, import-linter all green in CI; golden-set accuracy harness."],
        ["'What happens when the LLM/API is down?'", "Graceful degradation to UNVERIFIABLE + distinct error_flag (llm_parse_error / llm_unavailable / llm_validation_error / timeout); per-claim failure isolation; retriable 503 vs 422."],
    ],
    [38, 62],
)
h2("Code areas an auditor will inspect first")
bullets([
    "app/agents/verdict_synthesizer.py - the verdict logic, floor, calibration, arbiter (the heart).",
    "app/agents/evidence_ranking.py - deterministic scoring + reserve-opposing-slot + guards.",
    "app/utils/domain_tiers.py - the credibility resolver (is it defensible? curated + WP:RSP + TLD).",
    ".importlinter + app/utils/providers/ - the provider-abstraction boundary.",
    "app/agents/claim_extraction.py - the verbatim_span guard and language gate.",
    "tests/golden_set/ + plan/ACCURACY_REPORT.md - how accuracy is measured and the noise caveat.",
])
h2("Weaknesses they may point out (own them first)")
bullets([
    "MISLEADING recall is low and the detector is binary/noisy. (Owned: documented; v2 plan exists.)",
    "Single-run accuracy is noisy; one golden run is not authoritative. (Owned: the det-column tell + snapshot-harness plan.)",
    "No semantic relevance fallback. (Owned: deliberate trade-off; future optional rerank.)",
    "Confidence is an LLM number, calibrated heuristically, not frequency-validated. (Owned: future calibration work.)",
    "Free-tier operational limits (cold start, daily quota). (Owned: keep-alive cron; paid key removes the cap.)",
])
h2("How to defend the architectural choices")
bullets([
    "Determinism where it must be deterministic (credibility, recency, composite, floor) and LLM "
    "judgement where it adds value (relevance, stance, verdict), with the LLM constrained and "
    "audited - not trusted blindly.",
    "Every claim is falsifiable end-to-end: anchored to the source (verbatim_span), grounded in "
    "retrieved evidence (no model recall), and explained by a persisted reasoning chain.",
    "The system fails safe: every agent has a conservative default; nothing fabricates a verdict "
    "signal on error; provider abstraction + import-linter prevent vendor lock-in leaking into "
    "agents.",
])

pdf.output(OUT)
print("WROTE", OUT, "pages:", pdf.page_no())
