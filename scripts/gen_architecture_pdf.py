"""One-off: generate a compact human-readable architecture overview PDF.

Not part of the product. Run: python scripts/gen_architecture_pdf.py
Output: docs/ClaimTrace_Architecture_Overview.pdf
"""
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# ── palette ───────────────────────────────────────────────────────────────
INK = colors.HexColor("#1a1a2e")
ACCENT = colors.HexColor("#2563eb")
MUTED = colors.HexColor("#5b6478")
LIGHT = colors.HexColor("#eef2ff")
BORDER = colors.HexColor("#cbd5e1")
GREEN = colors.HexColor("#16a34a")
RED = colors.HexColor("#dc2626")
AMBER = colors.HexColor("#d97706")
PURPLE = colors.HexColor("#7c3aed")
GREY = colors.HexColor("#64748b")

ss = getSampleStyleSheet()


def style(name, **kw):
    base = kw.pop("parent", ss["Normal"])
    return ParagraphStyle(name, parent=base, **kw)


H1 = style("H1", fontName="Helvetica-Bold", fontSize=19, textColor=INK,
           spaceAfter=2, leading=22)
SUB = style("SUB", fontName="Helvetica", fontSize=10, textColor=MUTED,
            spaceAfter=10, leading=13)
H2 = style("H2", fontName="Helvetica-Bold", fontSize=13.5, textColor=ACCENT,
           spaceBefore=12, spaceAfter=5, leading=16)
H3 = style("H3", fontName="Helvetica-Bold", fontSize=11, textColor=INK,
           spaceBefore=7, spaceAfter=3, leading=13)
BODY = style("BODY", fontName="Helvetica", fontSize=9.5, textColor=INK,
             leading=13.5, spaceAfter=5, alignment=TA_LEFT)
SMALL = style("SMALL", fontName="Helvetica", fontSize=8.5, textColor=MUTED,
              leading=11.5, spaceAfter=4)
BULLET = style("BULLET", parent=BODY, leftIndent=4, spaceAfter=2.5)
CODE = style("CODE", fontName="Courier", fontSize=8.2, textColor=INK,
             leading=11, backColor=LIGHT, borderPadding=5, spaceAfter=6,
             spaceBefore=2)
CELL = style("CELL", fontName="Helvetica", fontSize=8.3, textColor=INK, leading=10.5)
CELLB = style("CELLB", fontName="Helvetica-Bold", fontSize=8.3, textColor=INK, leading=10.5)
CELLH = style("CELLH", fontName="Helvetica-Bold", fontSize=8.4, textColor=colors.white, leading=10.5)

story = []


def para(t, s=BODY):
    story.append(Paragraph(t, s))


def gap(h=4):
    story.append(Spacer(1, h))


def rule(c=BORDER, w=0.6):
    story.append(HRFlowable(width="100%", thickness=w, color=c,
                            spaceBefore=4, spaceAfter=6))


def bullets(items, s=BULLET):
    flow = [ListItem(Paragraph(t, s), leftIndent=10, value=None) for t in items]
    story.append(ListFlowable(flow, bulletType="bullet", bulletColor=ACCENT,
                              bulletFontSize=6, leftIndent=12, spaceBefore=1))


def tbl(rows, widths, header=True, body_style=CELL, align_first_left=True):
    data = []
    for r_i, row in enumerate(rows):
        srow = []
        for c_i, cell in enumerate(row):
            if r_i == 0 and header:
                srow.append(Paragraph(str(cell), CELLH))
            else:
                st = body_style
                srow.append(Paragraph(str(cell), st))
        data.append(srow)
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    cmds = [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, BORDER),
        ("LINEAFTER", (0, 0), (-2, -1), 0.4, BORDER),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
    ]
    if header:
        cmds += [("BACKGROUND", (0, 0), (-1, 0), ACCENT),
                 ("TOPPADDING", (0, 0), (-1, 0), 4),
                 ("BOTTOMPADDING", (0, 0), (-1, 0), 4)]
    t.setStyle(TableStyle(cmds))
    story.append(t)
    gap(6)


# ════════════════════════════════════════════════════════════════════════
# TITLE
# ════════════════════════════════════════════════════════════════════════
para("ClaimTrace — Architecture Cheat-Sheet", H1)
para("Real-time factual-claim verifier · Chrome MV3 extension + FastAPI backend · "
     "v1.0.0 (Option-2 verdict). Generated 2026-06-16.", SUB)
rule(ACCENT, 1.2)

para("What it does in one breath", H2)
para("You highlight text on a web page. The backend breaks it into up to 6 "
     "checkable claims, searches the web for evidence on each, scores how "
     "trustworthy and relevant each source is, looks for gaps and "
     "contradictions, then an LLM judge issues a verdict per claim "
     "(VERIFIED / FALSE / DISPUTED / MISLEADING_CONTEXT / UNVERIFIABLE). "
     "Results render in a sidebar. Entire V1 runs on free API tiers (~$0).")

para("The stack", H3)
bullets([
    "<b>Backend:</b> Python 3.12, FastAPI, async httpx, Pydantic v2.",
    "<b>LLM:</b> Google Gemini 2.5 Flash (default, free) behind a provider "
    "abstraction — swappable to Anthropic Claude via one env var.",
    "<b>Search:</b> Serper (primary) + Brave (optional fallback).",
    "<b>Frontend:</b> React 18 + TypeScript + Vite, Chrome MV3 extension.",
    "<b>Hosting:</b> Render free tier.",
])

# ════════════════════════════════════════════════════════════════════════
para("The 6 agents &amp; the pipeline", H2)
para("Six agents, fixed — never added, removed, or merged. The orchestrator "
     "runs extraction once, then fans out per-claim work in parallel "
     "(<font face='Courier'>asyncio.gather</font>), then synthesises verdicts. "
     "Agents never touch a vendor SDK directly — they only call the "
     "abstraction layer (<font face='Courier'>call_llm_with_retry</font>).")

para("Pipeline order", H3)
para(
    "<font face='Courier' size=8>POST /api/verify  →  Orchestrator</font><br/>"
    "<font face='Courier' size=8>1. ClaimExtraction (1×, all text)  →  up to 6 claims</font><br/>"
    "<font face='Courier' size=8>2. per claim, in parallel:</font><br/>"
    "<font face='Courier' size=8>&nbsp;&nbsp;&nbsp;EvidenceRetrieval → EvidenceRanking →"
    " {ContextAnalysis ‖ IntraConflict}</font><br/>"
    "<font face='Courier' size=8>3. CrossReference (1×, only if &ge;2 claims)</font><br/>"
    "<font face='Courier' size=8>4. VerdictSynthesis per claim "
    "(metrics → Judge → maybe Arbiter)</font>",
    SMALL)

para("Per-agent summary &amp; API calls", H3)
tbl([
    ["#", "Agent", "Job", "LLM calls", "Search calls"],
    ["1", "<b>Claim Extraction</b>",
     "Split highlighted text into &le;6 falsifiable claims.",
     "1 (per request)", "0"],
    ["2", "<b>Evidence Retrieval</b>",
     "Generate 3 search queries, fetch + clean sources. No ranking.",
     "1 / claim", "3 / claim (Serper)"],
    ["3", "<b>Evidence Ranking</b>",
     "Score relevance + assign role; pick top-5 by composite score.",
     "1 / claim", "0"],
    ["4", "<b>Context Analysis</b>",
     "Detect missing context that would mislead (gap detection).",
     "1 / claim", "0"],
    ["5", "<b>Intra-Claim Conflict</b>",
     "Find high-credibility sources that contradict each other.",
     "1 / claim", "0"],
    ["6", "<b>Cross-Reference</b>",
     "Find conflicts between different claims. Runs once, &ge;2 claims.",
     "1 (per request)", "0"],
    ["—", "<b>Verdict Synthesis</b>",
     "Deterministic metrics → LLM Judge decides → optional Arbiter.",
     "1 + maybe 1 / claim", "0"],
], [9 * mm, 30 * mm, 60 * mm, 33 * mm, 30 * mm])

para("<b>Rough cost per request</b> (C claims): "
     "<font face='Courier'>1 + C×(1+1+1+1+1) + arbiters + (1 if C&ge;2)</font> LLM calls. "
     "For a typical 3-claim request ≈ <b>16–19 LLM calls</b> and <b>~9 Serper searches</b>; "
     "a full 6-claim request can hit ~30+ LLM calls. This is why the Gemini free tier "
     "(20 requests/day) is exhausted by a single golden run.", SMALL)

story.append(PageBreak())

# ════════════════════════════════════════════════════════════════════════
para("Build phases (0 → 9, all COMPLETE)", H2)
para("Phases were strictly sequential: every agent's unit tests had to pass "
     "before it entered the orchestrator. Each maps to a spec section (§).", SMALL)
tbl([
    ["Phase", "Name", "What got built"],
    ["0", "Contracts",
     "All Pydantic models + LLM abstraction; domain-tier &amp; recency pure functions."],
    ["1", "Claim Extraction",
     "Agent 1: regex pre-filter, language gate, verbatim-span guard, &le;6 cap."],
    ["2", "Evidence Retrieval",
     "Agent 2: 3-query generation, Serper + Brave clients, dedup/clean."],
    ["3", "Evidence Ranking",
     "Agent 3: deterministic credibility+recency, LLM relevance+role, composite sort."],
    ["4", "Context + Orchestrator",
     "Agent 4 + the parallel asyncio pipeline with per-claim timeout + failure isolation."],
    ["4.5", "Intra-Claim Conflict",
     "Agent 5: credibility-gated contradiction detection."],
    ["5", "Cross-Reference",
     "Agent 6: cross-claim conflict detection (only when &ge;2 claims)."],
    ["6", "Verdict Synthesis + API",
     "Deterministic metrics, LLM Judge, Arbiter; full /api/verify endpoint."],
    ["7", "Extension Core",
     "MV3 manifest, content script (highlight capture), background worker, iframe bridge."],
    ["8", "Sidebar UI",
     "React render tree: verdict badges, confidence meter, source list, retry."],
    ["9", "Hardening &amp; Ship",
     "Security, failure matrix, perf, golden set (&ge;85% target), v1.0.0 release."],
], [13 * mm, 33 * mm, 116 * mm])

# ════════════════════════════════════════════════════════════════════════
para("How extraction actually works (Agent 1)", H2)
para("Extraction is mostly <b>deterministic</b> guarding around a single LLM call. "
     "Order of operations:", BODY)
story.append(ListFlowable([
    ListItem(Paragraph("<b>Regex pre-filter.</b> Drop sentences with strong opinion "
             "markers (<i>should, ought, believe, feel, think, hope, in my "
             "opinion</i>). Deliberately narrow — words like <i>will/suggest</i> "
             "are kept because they appear in real factual sentences.", BODY), leftIndent=10),
    ListItem(Paragraph("<b>Clean for LLM.</b> Strip Wikipedia annotations (IPA, "
             "reference brackets, icon chars) <i>before</i> language detection.", BODY), leftIndent=10),
    ListItem(Paragraph("<b>Language gate.</b> If text &ge;40 chars and not English "
             "(langdetect, 0.7 threshold) → return "
             "<font face='Courier'>language_not_supported</font>.", BODY), leftIndent=10),
    ListItem(Paragraph("<b>LLM call</b> (temp 0.2, JSON mode). Prompt forces "
             "extraction of true AND false/myth claims — truth is decided later, "
             "not here. Returns array of {text, type, verbatim_span}.", BODY), leftIndent=10),
    ListItem(Paragraph("<b>Verbatim-span hallucination guard (FR-12).</b> Each claim's "
             "verbatim_span must be found via <font face='Courier'>str.find()</font> "
             "in the cleaned text (both sides normalised for curly quotes / dashes). "
             "<b>If not found, the claim is silently dropped</b> — this stops the LLM "
             "inventing claims that aren't in the source.", BODY), leftIndent=10),
    ListItem(Paragraph("<b>Quality + type gate.</b> Require &ge;5 words (no fragments); "
             "validate type into one of economic / scientific / historical / "
             "political / medical / other; Pydantic-validate; hard cap at 6.", BODY), leftIndent=10),
], bulletType="1", leftIndent=14, bulletFormat="%s.", spaceBefore=2))
para("<b>Failure behaviour:</b> LLM returns junk twice → empty list (no claims). "
     "Provider down (429/5xx/timeout) → <font face='Courier'>llm_unavailable</font> "
     "(503 to user, retriable). These are kept distinct so the UI can say "
     "“engine down” vs “nothing to check.”", SMALL)

story.append(PageBreak())

# ════════════════════════════════════════════════════════════════════════
para("The formulas (all deterministic — no LLM)", H2)
para("These run as pure functions. The LLM never overrides them; they feed both "
     "the LLM judge and the safety floor.", SMALL)

para("1 · Domain credibility (0–10)", H3)
para("Resolved in 4 layers: (1) curated table + Wikipedia RSP list; (2) suffix "
     "patterns; (3) TLD heuristic — <font face='Courier'>.gov/.mil</font>→8.5, "
     "<font face='Courier'>.int</font>→8.0, <font face='Courier'>.edu/.ac.xx</font>→7.5; "
     "(4) unknown → 4.0 + <font face='Courier'>domain_unknown=True</font>. "
     "Outlets below 3.0 are auto-dropped.", BODY)

para("2 · Recency score (0–10, claim-type aware)", H3)
para("Penalty grows with source age; the half-life depends on claim type. "
     "HISTORICAL claims ignore recency entirely (always 10).", SMALL)
tbl([
    ["Claim type", "Full score (10) if age &le;", "Then decays to"],
    ["Economic / Political", "12 months", "70% &le;24mo, then 40%"],
    ["Scientific", "60 months", "80% &le;84mo, then 60%"],
    ["Medical", "24 months", "75% &le;48mo, then 50%"],
    ["Other", "18 months", "80%"],
    ["Historical", "always 10 (weight = 0)", "—"],
], [45 * mm, 60 * mm, 57 * mm])

para("3 · Composite source score", H3)
para("<font face='Courier'>composite = cred·0.50 + rel·0.30 + rec·0.20</font>  "
     "(default)<br/>"
     "<font face='Courier'>composite = cred·0.65 + rel·0.35</font>  "
     "(HISTORICAL — recency weight 0)", CODE)
para("Sources sort by composite; the top 5 go to the judge. "
     "<i>cred</i> = domain credibility, <i>rel</i> = LLM relevance (0–10, clamped), "
     "<i>rec</i> = recency.", SMALL)

para("4 · Evidence metrics (over the top-n sources)", H3)
para("<font face='Courier'>n = len(top5)</font><br/>"
     "<font face='Courier'>support_score       = support_count / n</font><br/>"
     "<font face='Courier'>contradiction_score = contradict_count / n</font><br/>"
     "<font face='Courier'>context_risk        = 1.0 if context gap else 0.0</font><br/>"
     "<font face='Courier'>avg_credibility     = mean(composite of top5)</font>", CODE)

para("5 · Confidence (calibrated LLM confidence)", H3)
para("<font face='Courier'>confidence = llm_conf × min(1, n/3) × (0.8 if any domain_unknown)</font><br/>"
     "<font face='Courier'>capped at 0.75 when intra_conflict_severity &gt; 0.2</font>", CODE)
para("Fewer sources → lower confidence; an unknown domain shaves 20%; an internal "
     "conflict caps the ceiling. On LLM failure it falls back to the deterministic "
     "<font face='Courier'>(avg_credibility/10) × agreement_factor</font>.", SMALL)

story.append(PageBreak())

# ════════════════════════════════════════════════════════════════════════
para("The verdict: Judge + Arbiter (Option 2)", H2)
para("This is the most important architectural decision. <b>The LLM Primary Judge "
     "decides the verdict.</b> The old deterministic rule is demoted to an advisory "
     "role — it no longer overrides the LLM.", BODY)

para("Three steps inside Verdict Synthesis", H3)
story.append(ListFlowable([
    ListItem(Paragraph("<b>Deterministic metrics (no LLM).</b> Compute the scores "
             "above + the <i>advisory</i> rule verdict (logged for audit, used as "
             "the fallback if the LLM call fails).", BODY), leftIndent=10),
    ListItem(Paragraph("<b>Primary Judge (LLM, temp 0).</b> Sees the claim + top-5 "
             "sources + metrics and <b>selects the verdict + confidence</b>. "
             "This is the answer the user sees.", BODY), leftIndent=10),
    ListItem(Paragraph("<b>Conflict Arbiter (LLM, conditional).</b> Fires only when "
             "there's a real conflict (<font face='Courier'>intra severity &ge;0.5</font> "
             "or any cross-claim pair &ge;0.6). It adjudicates the disagreement; its "
             "verdict <i>supersedes</i> the primary.", BODY), leftIndent=10),
], bulletType="1", leftIndent=14, bulletFormat="%s.", spaceBefore=2))

para("The only deterministic veto left: the VERIFIED safety floor", H3)
para("<font face='Courier'>if verdict==VERIFIED and (source_count&lt;2 or "
     "avg_credibility&lt;6.0): → UNVERIFIABLE</font>", CODE)
para("So the LLM can never declare something VERIFIED on thin or weak evidence. "
     "And if the LLM call itself fails (parse/validation/unavailable) → "
     "UNVERIFIABLE + an error flag, which drives the retry UX.", SMALL)
para("<b>Why this changed:</b> the old design let the deterministic rule override "
     "the LLM. A real bug: “water boils at 100°C” — the LLM correctly said "
     "VERIFIED, but the context agent over-fired and the rule forced "
     "MISLEADING_CONTEXT. Letting the LLM decide (with a thin floor) fixes that "
     "class of error.", SMALL)

para("What the 5 verdict tags mean", H3)
tbl([
    ["Tag", "Meaning (plain)"],
    ["<font color='#16a34a'><b>VERIFIED</b></font>",
     "Strong, credible evidence supports the claim. Floor enforced: &ge;2 sources, avg credibility &ge;6."],
    ["<font color='#dc2626'><b>FALSE</b></font>",
     "Credible evidence contradicts the claim — it's wrong."],
    ["<font color='#7c3aed'><b>DISPUTED</b></font>",
     "Credible sources genuinely disagree, or the claim conflicts with itself / other claims."],
    ["<font color='#d97706'><b>MISLEADING_CONTEXT</b></font>",
     "Technically supportable, but missing context makes it misleading (cherry-picked, stale, out of context)."],
    ["<font color='#64748b'><b>UNVERIFIABLE</b></font>",
     "Not enough credible evidence to decide, OR the engine failed/safety floor triggered."],
], [42 * mm, 120 * mm])
para("Advisory rule priority (fallback only): DISPUTED &gt; MISLEADING_CONTEXT "
     "&gt; FALSE &gt; VERIFIED &gt; UNVERIFIABLE.", SMALL)

story.append(PageBreak())

# ════════════════════════════════════════════════════════════════════════
para("Should you fine-tune? (Short answer: not yet)", H2)
para("Right now every “intelligent” step calls a general-purpose model "
     "(Gemini Flash) through the abstraction layer. Fine-tuning means training a "
     "custom model on your own labelled examples. For ClaimTrace, it is almost "
     "certainly <b>not</b> the highest-ROI next move. Here's the honest reasoning.", BODY)

para("Where your accuracy actually leaks (fix these first)", H3)
bullets([
    "<b>Retrieval quality.</b> The verdict can only be as good as the top-5 sources. "
    "If search returns weak pages, no model — fine-tuned or not — can save it. "
    "Better queries, more sources, better passage extraction = biggest win.",
    "<b>Prompt + calibration.</b> The judge and extraction prompts are doing the "
    "heavy lifting. Iterating prompts and the confidence formula is free and fast.",
    "<b>Deterministic inputs.</b> Ranking truncation, decontextualization, and "
    "credibility weighting feed BOTH the judge and the floor — cheap to improve.",
    "<b>Model tier.</b> Upgrading Flash → Gemini Pro or Claude Sonnet (one env var, "
    "thanks to the abstraction) usually beats fine-tuning a weaker model.",
])

para("Why fine-tuning is a poor fit here (today)", H3)
bullets([
    "<b>No labelled data.</b> Fine-tuning needs hundreds–thousands of "
    "(claim, sources, correct verdict) examples. You have a 16-claim golden set.",
    "<b>It can't add knowledge or fresh facts.</b> Fine-tuning shapes style/format, "
    "not world knowledge. Fact-checking is knowledge- and retrieval-bound, not "
    "format-bound — exactly the case where fine-tuning helps least.",
    "<b>Cost &amp; lock-in.</b> Fine-tuning leaves the free tier (training + hosting "
    "cost) and partly defeats the provider-swap abstraction you built.",
    "<b>Moving target.</b> Every prompt change would need re-training.",
])

para("When fine-tuning WOULD make sense later", H3)
bullets([
    "You've accumulated a large, clean, human-verified verdict dataset (thousands).",
    "A specific sub-task is stubborn and well-scoped — e.g. claim extraction or "
    "relevance scoring — where a small fine-tuned/distilled model could be cheaper "
    "and faster than calling a big model 30× per request.",
    "You want to cut cost/latency at scale by distilling the judge into a small model.",
])

para("Recommended order of investment", H3)
story.append(ListFlowable([
    ListItem(Paragraph("Improve retrieval (queries, source count, passage windows).", BODY), leftIndent=10),
    ListItem(Paragraph("Iterate the judge/extraction prompts + confidence calibration "
             "against an expanded golden set.", BODY), leftIndent=10),
    ListItem(Paragraph("Try a stronger model tier (Gemini Pro / Claude) — one env var.", BODY), leftIndent=10),
    ListItem(Paragraph("Only after all that, and with real labelled data, consider "
             "fine-tuning/distilling a narrow sub-task to cut cost.", BODY), leftIndent=10),
], bulletType="1", leftIndent=14, bulletFormat="%s.", spaceBefore=2))

rule(ACCENT, 1.0)
para("TL;DR — Six fixed agents, one extraction call + ~5 LLM calls per claim, "
     "deterministic scoring, an LLM judge that decides the verdict with a thin "
     "VERIFIED safety floor. To get better: fix retrieval and prompts and try a "
     "bigger model before you ever reach for fine-tuning.", SMALL)


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(20 * mm, 12 * mm, "ClaimTrace — Architecture Cheat-Sheet")
    canvas.drawRightString(190 * mm, 12 * mm, "Page %d" % doc.page)
    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(0.4)
    canvas.line(20 * mm, 14 * mm, 190 * mm, 14 * mm)
    canvas.restoreState()


doc = SimpleDocTemplate(
    "docs/ClaimTrace_Architecture_Overview.pdf",
    pagesize=A4,
    leftMargin=20 * mm, rightMargin=20 * mm,
    topMargin=16 * mm, bottomMargin=18 * mm,
    title="ClaimTrace Architecture Overview",
    author="ClaimTrace",
)
doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
print("OK -> docs/ClaimTrace_Architecture_Overview.pdf")
