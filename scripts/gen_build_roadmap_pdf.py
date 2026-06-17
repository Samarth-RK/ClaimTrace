"""One-off: generate an ordered, step-by-step BUILD GUIDE PDF from plan/ROADMAP.md.

Not part of the product. Run: python scripts/gen_build_roadmap_pdf.py
Output: docs/ClaimTrace_Build_Roadmap.pdf
"""
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

INK = colors.HexColor("#1a1a2e")
ACCENT = colors.HexColor("#2563eb")
MUTED = colors.HexColor("#5b6478")
LIGHT = colors.HexColor("#eef2ff")
BORDER = colors.HexColor("#cbd5e1")
GREEN = colors.HexColor("#16a34a")
GREENBG = colors.HexColor("#e7f6ed")
AMBERBG = colors.HexColor("#fdf3e3")
GREY = colors.HexColor("#64748b")

ss = getSampleStyleSheet()


def style(name, **kw):
    base = kw.pop("parent", ss["Normal"])
    return ParagraphStyle(name, parent=base, **kw)


H1 = style("H1", fontName="Helvetica-Bold", fontSize=19, textColor=INK, spaceAfter=2, leading=22)
SUB = style("SUB", fontName="Helvetica", fontSize=9.5, textColor=MUTED, spaceAfter=9, leading=13)
H2 = style("H2", fontName="Helvetica-Bold", fontSize=12.5, textColor=ACCENT, spaceBefore=10, spaceAfter=5, leading=15)
BODY = style("BODY", fontName="Helvetica", fontSize=9.5, textColor=INK, leading=13.5, spaceAfter=4, alignment=TA_LEFT)
SMALL = style("SMALL", fontName="Helvetica", fontSize=8.6, textColor=MUTED, leading=11.5, spaceAfter=3)
STEPTITLE = style("STEPTITLE", fontName="Helvetica-Bold", fontSize=11, textColor=INK, leading=13)
LBL = style("LBL", fontName="Helvetica-Bold", fontSize=8.4, textColor=ACCENT, leading=11)
VAL = style("VAL", fontName="Helvetica", fontSize=8.8, textColor=INK, leading=12)
NUMST = style("NUMST", fontName="Helvetica-Bold", fontSize=15, textColor=colors.white, leading=17, alignment=1)

story = []


def gap(h=4):
    story.append(Spacer(1, h))


def para(t, s=BODY):
    story.append(Paragraph(t, s))


def banner(title, lines, bg, edge):
    rows = [[Paragraph(title, style("bt", fontName="Helvetica-Bold", fontSize=10, textColor=edge, leading=13))]]
    for ln in lines:
        rows.append([Paragraph(ln, SMALL)])
    t = Table(rows, colWidths=[170 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("BOX", (0, 0), (-1, -1), 0.8, edge),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t)
    gap(7)


def step(num, title, do, files, cost, verify, depends=None):
    """Render one numbered build step as a kept-together card."""
    badge = Table([[Paragraph(str(num), NUMST)]], colWidths=[11 * mm], rowHeights=[11 * mm])
    badge.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), ACCENT),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    head = Table([[badge, Paragraph(title, STEPTITLE)]], colWidths=[13 * mm, 157 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                              ("LEFTPADDING", (1, 0), (1, 0), 4)]))

    def row(lbl, val):
        return [Paragraph(lbl, LBL), Paragraph(val, VAL)]

    detail_rows = [row("Do", do), row("Files", files), row("API cost", cost)]
    if depends:
        detail_rows.append(row("Depends on", depends))
    detail_rows.append(row("Verify", verify))
    det = Table(detail_rows, colWidths=[22 * mm, 148 * mm])
    det.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("LINEBELOW", (0, 0), (-1, -2), 0.3, BORDER),
        ("BACKGROUND", (0, 0), (0, -1), LIGHT),
    ]))
    story.append(KeepTogether([head, Spacer(1, 3), det, Spacer(1, 9)]))


# ── Title ────────────────────────────────────────────────────────────────
para("ClaimTrace — Step-by-Step Build Guide", H1)
para("Ordered execution sequence (mirrors plan/ROADMAP.md). Do steps top-to-bottom; each lists "
     "what to change, which files, what it costs in API, and how to verify. Generated 2026-06-17.", SUB)
story.append(HRFlowable(width="100%", thickness=1.2, color=ACCENT, spaceAfter=8))

# ── Where we start ───────────────────────────────────────────────────────
banner("STARTING POINT (measured)", [
    "Verdict = Option 2 (LLM judge decides). Baseline: <b>74.3%</b> (26/35) on Groq, vs deterministic 48.6%.",
    "Per-type: FALSE 7/9 · VERIFIED 8/8 · MISLEADING 5/5 · UNVERIFIABLE 5/6 · <b>DISPUTED 1/7 (the weak one)</b>.",
    "Golden set = 35 real-world misinformation claims. Iterate on Groq; Gemini (20/day) is demo-only.",
], LIGHT, ACCENT)

banner("ALREADY DONE — do not redo", [
    "Dissent retrieval query · judge DISPUTED-vs-MISLEADING prompt + guard · extraction intervention fix ·",
    "local golden runner + --filter · 35-claim set · Groq provider wired · Option-2 baseline recorded.",
], GREENBG, GREEN)

# ── Steps ────────────────────────────────────────────────────────────────
para("The build sequence", H2)

step(0, "Set up the cheap iteration loop (once)",
     do="Set <font face='Courier'>LLM_PROVIDER=groq</font> and <font face='Courier'>SKIP_LLM_QUERY_GEN=true</font> in .env. Keep the Gemini key for the live demo only.",
     files=".env",
     cost="None.",
     verify="Run any claim through run_golden_local.py and confirm it uses Groq.")

step(1, "Transparency display — show what's already computed (ZERO LLM)",
     do="Surface in the sidebar: a support-vs-contradiction tally (\"3 of 5 support, 1 contradicts\"); each source's credibility + tier + recency, flagging unknown domains; and supporting/opposing source lists grouped from the existing role labels. (The explanation text already renders via ReasoningPanel.)",
     files="extension/sidebar/components/*",
     cost="None — frontend only; data already computed.",
     verify="cd extension &amp;&amp; npm run test (vitest), or load the extension and eyeball one claim.")

step(2, "Fix DISPUTED — reserve a top-5 slot for an opposing source (handoff Option 1)",
     do="In ranking, guarantee one top-5 slot for a dissenting/contradicting source whenever one exists, so the judge actually sees both sides. (Dissent is already retrieved — it just gets out-ranked out of the top-5, which is why DISPUTED is stuck at 1–2/7.)",
     files="app/agents/evidence_ranking.py",
     cost="Build = free; measure on Groq.",
     verify="run_golden_local.py disputed-test --filter=disputed → DISPUTED &ge;4/7 with NO FALSE/VERIFIED/MISLEADING regression.")

step(3, "Fix the 600-char ranking truncation",
     do="Send the full claim-relevant window (new env RANKING_CONTENT_CHARS, ~1500–2000) to the relevance/role LLM; keep display_summary at 500 for the UI. The role label is the #1 verdict input and today it's judged from a near-meta-description.",
     files="app/agents/evidence_ranking.py (~line 105)",
     cost="More tokens per ranking call — NOT more requests.",
     verify="pytest tests/unit -q; then re-measure on Groq.")

step(4, "Credibility-weight support / contradiction",
     do="Weight each source's vote by its composite_score instead of counting roles equally (support_count/n), so CDC/Nature outweigh three weak unknown blogs.",
     files="app/agents/verdict_synthesizer.py (~line 211)",
     cost="Free to build (deterministic).",
     verify="pytest tests/unit -q (may need a small threshold retune); re-measure on Groq.")

step(5, "Decontextualize claims in extraction",
     do="Instruct the extractor to emit standalone claims — resolve pronouns and pull the entity/date from surrounding text into the claim text — so queries actually retrieve. Keep the verbatim_span str.find() guard intact (only text becomes self-contained).",
     files="app/agents/claim_extraction.py (_SYSTEM_PROMPT)",
     cost="Free to build (prompt only); measure on Groq.",
     verify="Inspect generated queries/extractions; re-measure — fewer \"good claim → UNVERIFIABLE\".")

step(6, "Upgrade the verdict explanation — structured & evidence-tied",
     do="Make the judge's existing call return a templated justification for every non-VERIFIED label (MISLEADING: what's supported / what's missing / why; DISPUTED: side A / side B / point of disagreement) + the \"evidence from BOTH sides?\" hard rule. Derive supporting/opposing lists from the role labels (no re-listing).",
     files="app/agents/verdict_synthesizer.py (system_content); optional models.py + sidebar/types.ts for first-class fields",
     cost="Uses the LLM but 0 EXTRA requests (same judge call).",
     depends="Step 2 — the \"both sides\" rule needs opposing evidence to be present.",
     verify="Inspect explanations on a few claims; re-measure DISPUTED/MISLEADING on Groq.")

step(7, "News positioning — small iteration set + news few-shot",
     do="Add tests/golden_set/claims_news.json (~12–15 current-events/contested claims, ~3 per verdict type) + a --golden=&lt;path&gt; flag on the runner. Add news-flavored few-shot examples to extraction (type labels) and the judge (DISPUTED-vs-MISLEADING boundary).",
     files="tests/golden_set/claims_news.json (new) · scripts/run_golden_local.py · claim_extraction.py · verdict_synthesizer.py",
     cost="Few-shot = free static text; measure on Groq.",
     verify="run_golden_local.py news --golden=tests/golden_set/claims_news.json")

step(8, "Measure & lock in",
     do="After each change above, re-run on Groq with a fresh label and compare per-type accuracy. Keep what moves the number; revert anything that regresses FALSE or VERIFIED.",
     files="scripts/run_golden_local.py",
     cost="Groq only — Gemini untouched.",
     verify="Targets: DISPUTED &ge;4/7, FALSE &ge;7/9, VERIFIED 8/8, overall &ge;85% on the full re-baseline.")

step(9, "Deploy",
     do="Pick the quota/cost path (Groq grunt-routing vs Gemini billing — still OPEN). Deploy the backend to Render, set env vars, confirm /health + /ready, wire UptimeRobot. Build the extension pointed at the Render URL. Put the measured accuracy number in the README as the headline.",
     files="render.yaml / Render env · extension/ build config · README.md",
     cost="Gemini (demo) or Groq.",
     verify="curl &lt;render-url&gt;/health + /ready green; highlight a live news claim → sidebar verdict end-to-end.")

# ── Frozen note ──────────────────────────────────────────────────────────
story.append(HRFlowable(width="100%", thickness=0.8, color=BORDER, spaceBefore=2, spaceAfter=6))
para("Frozen (not on this list): no 7th agent, no 6th verdict type. Every accuracy gain above fits "
     "inside the existing 6 agents + 5 verdicts, so neither is needed — both are spec-level changes "
     "if ever wanted. Fine-tuning is deferred (needs a large labelled dataset first).", SMALL)


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(20 * mm, 12 * mm, "ClaimTrace — Step-by-Step Build Guide")
    canvas.drawRightString(190 * mm, 12 * mm, "Page %d" % doc.page)
    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(0.4)
    canvas.line(20 * mm, 14 * mm, 190 * mm, 14 * mm)
    canvas.restoreState()


doc = SimpleDocTemplate(
    "docs/ClaimTrace_Build_Roadmap.pdf",
    pagesize=A4,
    leftMargin=20 * mm, rightMargin=20 * mm,
    topMargin=16 * mm, bottomMargin=18 * mm,
    title="ClaimTrace Build Roadmap",
    author="ClaimTrace",
)
doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
print("OK -> docs/ClaimTrace_Build_Roadmap.pdf")
