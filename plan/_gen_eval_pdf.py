"""One-off generator for the ClaimTrace evaluation + v2 roadmap PDF.
Uses fpdf2 (core Helvetica font => latin-1 only), so all text is ASCII-sanitised.
Run: .venv/Scripts/python.exe plan/_gen_eval_pdf.py
"""

from fpdf import FPDF
from fpdf.enums import XPos, YPos

OUT = "plan/ClaimTrace_Evaluation_and_V2_Roadmap.pdf"

NAVY = (23, 42, 77)
TEAL = (20, 130, 120)
GREY = (90, 100, 115)
LIGHT = (235, 238, 243)
RED = (170, 50, 50)


def s(t: str) -> str:
    rep = {
        "—": "-", "–": "-", "‘": "'", "’": "'",
        "“": '"', "”": '"', "→": "->", "≥": ">=",
        "≤": "<=", "×": "x", "✅": "Yes", "⚠️": "Partial",
        "⚠": "Partial", "❌": "No", "…": "...", "≈": "~",
        "·": "-", " ": " ",
    }
    for k, v in rep.items():
        t = t.replace(k, v)
    return t.encode("latin-1", "replace").decode("latin-1")


class PDF(FPDF):
    def header(self):
        if self.page_no() == 1:
            return
        self.set_font("Helvetica", "", 8)
        self.set_text_color(*GREY)
        self.cell(0, 6, "ClaimTrace - Evaluation & v2 Roadmap", align="L")
        self.cell(0, 6, f"p.{self.page_no()}", align="R",
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(2)

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "I", 7)
        self.set_text_color(*GREY)
        self.cell(0, 6, s("Internal - generated 2026-06-22 - source: live test on The Hindu "
                          "(US-Iran/Hormuz) + external review"), align="C")


pdf = PDF(format="A4")
pdf.set_auto_page_break(auto=True, margin=16)
pdf.set_margins(16, 16, 16)
pdf.add_page()
W = pdf.epw  # effective page width


def h1(t):
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 14)
    pdf.set_text_color(*NAVY)
    pdf.multi_cell(0, 7, s(t), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_draw_color(*TEAL)
    pdf.set_line_width(0.5)
    y = pdf.get_y() + 0.5
    pdf.line(pdf.l_margin, y, pdf.l_margin + W, y)
    pdf.ln(3)


def h2(t):
    pdf.ln(1)
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(*TEAL)
    pdf.multi_cell(0, 6, s(t), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(0.5)


def body(t):
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_text_color(30, 30, 30)
    pdf.multi_cell(0, 5, s(t), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1)


def bullets(items):
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_text_color(30, 30, 30)
    for it in items:
        x = pdf.get_x()
        pdf.set_font("Helvetica", "B", 9.5)
        pdf.cell(5, 5, s("-"))
        pdf.set_font("Helvetica", "", 9.5)
        pdf.multi_cell(W - 5, 5, s(it), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_x(x)
    pdf.ln(1)


def table(headers, rows, widths):
    tot = sum(widths)
    cw = [w / tot * W for w in widths]
    # header
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_fill_color(*NAVY)
    pdf.set_text_color(255, 255, 255)
    line_h = 5
    for i, htxt in enumerate(headers):
        pdf.cell(cw[i], 6, s(htxt), border=0, align="L", fill=True)
    pdf.ln(6)
    # rows
    pdf.set_text_color(30, 30, 30)
    fill = False
    for row in rows:
        # compute height by max wrapped lines
        pdf.set_font("Helvetica", "", 8.3)
        n_lines = 1
        for i, cell in enumerate(row):
            lines = pdf.multi_cell(cw[i], line_h, s(cell), dry_run=True,
                                   output="LINES", new_x=XPos.RIGHT, new_y=YPos.TOP)
            n_lines = max(n_lines, len(lines))
        rh = n_lines * line_h
        if pdf.get_y() + rh > pdf.page_break_trigger:
            pdf.add_page()
        if fill:
            pdf.set_fill_color(*LIGHT)
        x0, y0 = pdf.get_x(), pdf.get_y()
        for i, cell in enumerate(row):
            pdf.set_xy(x0 + sum(cw[:i]), y0)
            pdf.multi_cell(cw[i], line_h, s(cell), border="B", align="L",
                           fill=fill, new_x=XPos.RIGHT, new_y=YPos.TOP,
                           max_line_height=line_h)
        pdf.set_xy(x0, y0 + rh)
        fill = not fill
    pdf.ln(2)


# ---------------- TITLE ----------------
pdf.set_fill_color(*NAVY)
pdf.rect(0, 0, pdf.w, 42, "F")
pdf.set_xy(16, 12)
pdf.set_font("Helvetica", "B", 22)
pdf.set_text_color(255, 255, 255)
pdf.cell(0, 10, "ClaimTrace", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
pdf.set_x(16)
pdf.set_font("Helvetica", "", 12)
pdf.set_text_color(150, 220, 210)
pdf.cell(0, 8, s("Real-case Evaluation, Immediate Plan & v2 Roadmap"))
pdf.ln(34)

body("Case: a live test of the ClaimTrace extension on a The Hindu article "
     "(\"U.S., Iran reach deal to stop fighting, open Hormuz\"), cross-checked against an "
     "external ChatGPT review. This document records (1) what the engine produced, (2) an "
     "independent Claude evaluation, (3) a ChatGPT-vs-Claude comparison, (4) the one immediate "
     "fix, and (5) the deferred v2 backlog. No code has been changed; implementation is pending "
     "your decision.")

# ---------------- 1. EXEC SUMMARY ----------------
h1("1. Executive summary")
bullets([
    "The engine performed well on a hard, ambiguous real-world claim. The hardest sub-claim "
    "(\"the U.S. WILL lift its naval blockade\") correctly returned UNVERIFIABLE, and the "
    "external review independently reached the SAME final verdict.",
    "The product's strength - verdict quality plus the transparency layer - is confirmed by both "
    "reviewers. That is the moat and it is already shipped (Phase A).",
    "Exactly one real UI bug surfaced: a future-prediction claim is correctly UNVERIFIABLE but the "
    "sidebar explains it as \"not enough credible evidence\" while showing 4 supporting sources - "
    "self-contradictory to a user.",
    "Recommended direction: ship + demo now; fix the one copy bug (no quota); defer the deep "
    "\"reasoning-engine\" rewrite to a funded v2 (infeasible on the free tier, high regression risk).",
])

# ---------------- 2. WHAT CLAIMTRACE PRODUCED ----------------
h1("2. The case & what ClaimTrace produced")
body("Highlighted text: \"Donald Trump said that a peace deal with Iran is 'now complete,' "
     "announcing the Strait of Hormuz is open and the United States will lift its naval blockade.\"")
body("ClaimTrace extracted TWO claims (not three). The attributed speech-act \"Trump said a peace "
     "deal is complete\" was dropped by extraction - arguably correct: it is reported speech with "
     "no falsifiable factual core.")

h2("C1 - \"The Strait of Hormuz is open.\"  ->  VERIFIED (confidence 73%)")
body("Source quality 73%, Agreement Strong. 5 sources, avg reliability 7.1/10. "
     "Evidence: 2 support, 0 contradict, 3 neutral.")
table(["Source", "Overall", "Role", "Trust"],
      [["reuters.com", "8.3", "Supporting", "medium"],
       ["cnn.com", "7.1", "Supporting", "medium (undated)"],
       ["tufts.edu", "7.5", "Neutral", "medium"],
       ["reuters.com", "7.1", "Neutral", "medium"],
       ["*.gov", "6.3", "Neutral", "high"]],
      [34, 16, 24, 26])

h2("C2 - \"The United States will lift its naval blockade.\"  ->  UNVERIFIABLE")
body("5 sources, avg reliability 7.7/10. Evidence: 4 support, 0 contradict, 1 neutral. "
     "Overall confidence bar: 37/100. The inter-claim conflict banner fired.")
table(["Source", "Overall", "Role", "Trust"],
      [["dw.com", "8.8", "Supporting", "medium"],
       ["pbs.org", "8.0", "Supporting", "medium (undated)"],
       ["nbcnews.com", "7.7", "Supporting", "medium (undated)"],
       ["aljazeera.com", "7.7", "Supporting", "medium (undated)"],
       ["thehill.com", "6.5", "Neutral", "medium"]],
      [34, 16, 24, 26])

# ---------------- 3. INDEPENDENT FINDINGS ----------------
h1("3. Independent Claude findings")
h2("Verdict assessment")
bullets([
    "C2 UNVERIFIABLE = correct, and the mechanism the review missed: the claim is a FUTURE "
    "prediction (\"will lift\"), so the P3 checkability gate routes it to UNVERIFIABLE by design. "
    "The review credited \"did not over-verify\" but named the wrong cause.",
    "C1 VERIFIED = defensible but slightly over-confident. Only 2 of 5 sources actively support; 3 "
    "are NEUTRAL and at least one neutral headline is hedged. It clears the VERIFIED floor "
    "(>=2 sources, avg >=6.0) but \"broadly point the same way\" oversells a 2-support/3-neutral split.",
])
h2("Bugs / issues found independently")
bullets([
    "UNVERIFIABLE-reason copy bug (the immediate fix): 4 supporting sources + \"not enough credible "
    "evidence\" is contradictory; the true reason is \"future prediction / not checkable yet.\"",
    "Inter-claim conflict banner is opaque: it says claims \"contradict\" without which/why, and C1 "
    "(Hormuz open) and C2 (blockade lifted) are not semantically contradictory - the conflict is "
    "source-level.",
    "C1 VERIFIED is borderline over-confident on a 2-support / 3-neutral split.",
    "Tense/state blindness: the claim says \"will lift\" (future) while the 4 supporting sources say "
    "it HAS been / is being lifted (past) - the evidence may have overtaken the claim.",
])

# ---------------- 4. COMPARISON ----------------
h1("4. Comparison - ChatGPT review vs Claude review")
h2("Where the two agree")
bullets([
    "Transparency/explainability is the strength (validated; it is the moat and it is shipped).",
    "Stance precision is the real weak axis (the support/neutral boundary is permissive).",
    "Context-gap recall is weak (MISLEADING is the measured-weakest category, 2/6).",
    "It is already more than an LLM wrapper - real deterministic structure.",
])
h2("Where Claude corrects the ChatGPT review")
bullets([
    "It mis-decomposed the claim (assumed 3; ClaimTrace made 2) and never noticed the dropped "
    "attribution claim - it graded against its own assumed breakdown.",
    "Its \"missed contradiction (continued patrol presence)\" is speculative. The sharper, "
    "evidence-grounded issue is a tense/state mismatch (will vs has), visible in the source titles.",
    "It frames a 5-phase \"reasoning engine\" as a tidy roadmap; it is a research rewrite "
    "(~3-9x LLM calls/claim), infeasible on the free tier, and high regression risk (stance change "
    "P1b already regressed and was reverted).",
])
h2("Calibrated scoring (out of 10)")
table(["Axis", "ChatGPT", "Claude", "Note"],
      [["Verdict quality", "9", "8.5", "Both C1/C2 right; C1 slightly over-confident"],
       ["Explainability", "9.5", "9", "Strong; conflict banner is the gap"],
       ["Source scoring", "8", "7.5", "Solid; support/neutral boundary loose"],
       ["Stance precision", "6", "6", "Agree - the real weak axis"],
       ["Context awareness", "5", "5.5", "Conservative by design, not broken"],
       ["Semantic/temporal", "6", "5", "Tense/state blindness is the sharper gap"],
       ["Claim decomposition", "4", "6", "Dropping the attribution claim was reasonable"]],
      [30, 14, 12, 60])

# ---------------- 5. IMMEDIATE PLAN ----------------
h1("5. Immediate plan - the one fix (no quota, frontend only)")
body("Root cause (confirmed in app/agents/verdict_synthesizer.py): there are TWO UNVERIFIABLE "
     "paths - (1) a fast-path \"insufficient evidence\" that fires only when n < 2 OR "
     "avg_credibility < 4.0, and (2) the LLM checkability gate \"not checkable\" (prediction / "
     "unfalsifiable) that fires WITH >=2 credible sources present. The frontend "
     "(extension/sidebar/lib/verdictSummary.ts) collapses both into one string, "
     "\"There is not enough credible evidence to reach a verdict\" - wrong for path 2.")
h2("Fix")
bullets([
    "Mirror the backend condition in the frontend: a UNVERIFIABLE verdict is the \"not checkable\" "
    "case when sources >= 2 AND avg composite >= 4.0; otherwise it is genuine \"insufficient evidence.\"",
    "Files: lib/verdictSummary.ts (sources-aware helper), lib/analysisNarrative.ts (\"What this "
    "means\" step), components/ClaimCard.tsx (the meaning line). Reuse avgComposite() / tallyRoles().",
    "New copy for not-checkable: \"We can't fact-check this one yet - for example a prediction about "
    "the future or a claim that can't be proven - so we're not rating it true or false, even though "
    "related reporting exists.\"",
    "Tests: UNVERIFIABLE with >=2 good sources -> new copy; with <2 sources -> old copy. Verify with "
    "tsc + vitest + build. No backend change, no LLM quota.",
])
body("After the fix, direction is unchanged: Phase B (deploy backend to Render + point the "
     "extension + keep-alive ping) and Phase C (demo: 3 rehearsed claims + the \"evidence pipeline, "
     "not a chatbot\" pitch).")

# ---------------- 6. V2 BACKLOG ----------------
h1("6. v2 backlog (deferred, cost-honest)")
table(["ID", "Item", "Value", "Cost / risk", "Free tier?", "Call"],
      [["V2-1", "UNVERIFIABLE-reason copy fix", "High", "Tiny, frontend", "Yes", "DO NOW"],
       ["V2-2", "Inter-claim conflict explainer (which/why)", "Med", "Small, frontend", "Yes", "Cheap follow-up"],
       ["V2-3", "Tense/state awareness (will vs has) in judge", "High", "Med, prompt + re-validate", "Partial", "v2, paid Groq"],
       ["V2-4", "Stance precision: support vs neutral (retry P1b)", "High", "Med, regression-prone", "No", "v2 + snapshot harness"],
       ["V2-5", "Context-gap recall (P2 archetypes)", "Med", "Med, noisy", "No", "v2"],
       ["V2-6", "Presupposition decomposition + semantic contradiction", "High", "Very high, rewrite, ~3-9x LLM", "No", "v2 research, funded"]],
      [10, 50, 13, 34, 16, 28])

h2("Bottom line")
body("The engine is sound and the transparency layer is its edge. The honest next leaps - "
     "tense/state awareness and stance precision - are both quota-bound, so the right move now is "
     "the no-cost copy fix, then ship + demo, and treat the reasoning-engine rewrite (V2-6) as a "
     "funded v2. The external review's praise validates this exact direction.")

pdf.output(OUT)
print("WROTE", OUT)
