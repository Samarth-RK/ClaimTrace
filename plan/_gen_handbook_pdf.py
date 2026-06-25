"""Generator for the ClaimTrace technical handbook PDF — readable, plain-English style.
Derived from the actual codebase (traced 2026-06-25). fpdf2 core fonts => ASCII-sanitised.
Run: .venv/Scripts/python.exe plan/_gen_handbook_pdf.py
"""

from fpdf import FPDF
from fpdf.enums import XPos, YPos

OUT = "plan/ClaimTrace_Technical_Handbook.pdf"
NAVY = (22, 40, 74)
TEAL = (17, 122, 112)
GREY = (95, 105, 120)
SOFT = (238, 242, 246)
CALL = (235, 245, 243)   # callout fill
EXAMP = (245, 243, 250)  # example fill


def s(t: str) -> str:
    rep = {
        "—": "-", "–": "-", "‘": "'", "’": "'", "“": '"', "”": '"',
        "→": "->", "≥": ">=", "≤": "<=", "×": "x", "✅": "[done]",
        "⚠️": "[!]", "⚠": "[!]", "❌": "[no]", "…": "...", "≈": "~",
        "·": "-", " ": " ", "‑": "-",
    }
    for k, v in rep.items():
        t = t.replace(k, v)
    return t.encode("latin-1", "replace").decode("latin-1")


pdf = FPDF(format="A4")
pdf.set_auto_page_break(auto=True, margin=18)
pdf.set_margins(18, 16, 18)
W = 174


def _space(min_room):
    if pdf.get_y() > (297 - 18 - min_room):
        pdf.add_page()


def h1(t):
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 17)
    pdf.set_text_color(*NAVY)
    pdf.multi_cell(0, 8.5, s(t), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_draw_color(*TEAL)
    pdf.set_line_width(0.7)
    y = pdf.get_y() + 1
    pdf.line(pdf.l_margin, y, pdf.l_margin + W, y)
    pdf.ln(4)


def h2(t):
    _space(30)
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 12.5)
    pdf.set_text_color(*TEAL)
    pdf.multi_cell(0, 6.5, s(t), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1.5)


def h3(t):
    _space(24)
    pdf.ln(1)
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.set_text_color(45, 45, 50)
    pdf.multi_cell(0, 5.4, s(t), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(0.5)


def body(t):
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(30, 30, 34)
    pdf.multi_cell(0, 5.3, s(t), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2.2)


def lead(t):
    pdf.set_font("Helvetica", "I", 10.5)
    pdf.set_text_color(*GREY)
    pdf.multi_cell(0, 5.4, s(t), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2.5)


def bullets(items):
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(30, 30, 34)
    for it in items:
        _space(12)
        x = pdf.get_x()
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(*TEAL)
        pdf.cell(5, 5.3, s("-"))
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(30, 30, 34)
        pdf.multi_cell(W - 5, 5.3, s(it), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_x(x)
    pdf.ln(2)


def box(text, title=None, fill=CALL, accent=TEAL):
    pdf.ln(1)
    pad = 3
    # measure
    pdf.set_font("Helvetica", "", 9.6)
    inner_w = W - 2 * pad - 2
    lines = pdf.multi_cell(inner_w, 5.0, s(text), dry_run=True, output="LINES",
                           new_x=XPos.RIGHT, new_y=YPos.TOP)
    th = len(lines) * 5.0
    extra = 6 if title else 0
    boxh = th + extra + 2 * pad
    _space(boxh + 4)
    x0, y0 = pdf.get_x(), pdf.get_y()
    pdf.set_fill_color(*fill)
    pdf.rect(x0, y0, W, boxh, "F")
    pdf.set_fill_color(*accent)
    pdf.rect(x0, y0, 1.6, boxh, "F")
    pdf.set_xy(x0 + pad + 2, y0 + pad)
    if title:
        pdf.set_font("Helvetica", "B", 9.8)
        pdf.set_text_color(*accent)
        pdf.multi_cell(inner_w, 5.2, s(title), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_x(x0 + pad + 2)
    pdf.set_font("Helvetica", "", 9.6)
    pdf.set_text_color(40, 40, 45)
    pdf.multi_cell(inner_w, 5.0, s(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_xy(x0, y0 + boxh)
    pdf.ln(3.5)


def mono(lines):
    pdf.ln(1)
    pdf.set_font("Courier", "", 8.2)
    pdf.set_fill_color(*SOFT)
    pdf.set_text_color(25, 25, 25)
    for ln in lines:
        _space(8)
        pdf.multi_cell(0, 4.4, s(ln), new_x=XPos.LMARGIN, new_y=YPos.NEXT, fill=True)
    pdf.ln(2.5)


def table(headers, rows, widths):
    tot = sum(widths)
    cw = [w / tot * W for w in widths]
    line_h = 4.6

    def head():
        pdf.set_font("Helvetica", "B", 8)
        pdf.set_fill_color(*NAVY)
        pdf.set_text_color(255, 255, 255)
        for i, h in enumerate(headers):
            pdf.cell(cw[i], 5.6, s(h), border=0, align="L", fill=True)
        pdf.ln(5.6)

    head()
    pdf.set_text_color(30, 30, 34)
    fill = False
    for row in rows:
        pdf.set_font("Helvetica", "", 7.8)
        n = 1
        for i, c in enumerate(row):
            ls = pdf.multi_cell(cw[i], line_h, s(c), dry_run=True, output="LINES",
                                new_x=XPos.RIGHT, new_y=YPos.TOP)
            n = max(n, len(ls))
        rh = n * line_h
        if pdf.get_y() + rh > pdf.page_break_trigger:
            pdf.add_page()
            head()
        pdf.set_fill_color(*SOFT)
        x0, y0 = pdf.get_x(), pdf.get_y()
        for i, c in enumerate(row):
            pdf.set_xy(x0 + sum(cw[:i]), y0)
            pdf.multi_cell(cw[i], line_h, s(c), border="B", align="L", fill=fill,
                           new_x=XPos.RIGHT, new_y=YPos.TOP, max_line_height=line_h)
        pdf.set_xy(x0, y0 + rh)
        fill = not fill
    pdf.ln(3)


# ===================== COVER =====================
pdf.add_page()
pdf.set_fill_color(*NAVY)
pdf.rect(0, 0, pdf.w, 70, "F")
pdf.set_xy(18, 20)
pdf.set_font("Helvetica", "B", 30)
pdf.set_text_color(255, 255, 255)
pdf.cell(0, 14, "ClaimTrace", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
pdf.set_x(18)
pdf.set_font("Helvetica", "", 13)
pdf.set_text_color(150, 222, 212)
pdf.cell(0, 9, "A Plain-English Technical Handbook")
pdf.ln(60)
lead("This handbook explains ClaimTrace from top to bottom in ordinary language. It is written so "
     "that after reading it you can confidently explain how the whole system works - what each "
     "part does, why it exists, and how a highlighted sentence becomes a fact-checked verdict - "
     "even to someone who has never seen the code.")
body("Everything here is taken from the real, current codebase (traced on 25 June 2026). Where "
     "this document and the code ever disagree, trust the code, and cross-check with "
     "docs/CODEMAP.md (a one-line index of every file).")
box("The one myth to clear up first: ClaimTrace does NOT use embeddings, vector search, or a "
    "model like all-MiniLM. People assume any \"AI search\" tool works that way. ClaimTrace does "
    "not. It ranks evidence using plain arithmetic (a credibility score plus a recency score) and "
    "asks a language model only to judge how relevant each source is and whether it agrees or "
    "disagrees with the claim. Keep this in mind throughout.",
    title="Read this first", fill=EXAMP, accent=(120, 80, 170))

# ===================== 1. OVERVIEW =====================
h1("1. What ClaimTrace Is, in Plain Terms")
lead("Start here. This section gives you the whole idea in a few paragraphs before we go deeper.")

body("ClaimTrace is a tool that fact-checks text while you read. It has two parts: a Chrome "
     "browser extension (what the user sees and clicks) and a backend server (where the actual "
     "checking happens). You highlight a sentence on any web page, and a sidebar slides in and "
     "tells you whether credible sources support it, contradict it, or whether it is technically "
     "true but missing important context - and it shows you exactly why.")

h2("The problem it solves")
body("Misinformation spreads faster than anyone can check it. If you read a surprising claim - "
     "say, \"electric vehicles produce zero emissions\" - you usually have no quick way to find "
     "out whether that is true, false, or misleading. You would have to open a search engine, "
     "read several articles, weigh which sources to trust, and form a judgement. ClaimTrace does "
     "that whole process for you in a few seconds, and - this is the important part - it shows its "
     "work so you can decide whether to trust the answer.")

h2("Why it is not \"just ChatGPT with web search\"")
body("This is the question every reviewer asks, so it is worth answering clearly. A plain "
     "LLM-wrapper would paste your text into a chatbot, let it search the web, and repeat whatever "
     "the model says. ClaimTrace is built very differently, and the differences are the whole "
     "point:")
bullets([
    "It is a team of specialists, not one chatbot. Seven separate steps each do one job: pull out "
    "the claims, search for evidence, score the sources, look for missing context, look for "
    "disagreements between sources, look for disagreements across claims, and finally decide the "
    "verdict. Each step has a strict, checkable contract.",
    "The trust scores are pure maths, not opinion. How credible a website is (is it a .gov, a "
    "university, a known outlet, or an unknown blog?) and how recent an article is are calculated "
    "by fixed formulas. The language model is explicitly told it may NOT change those numbers.",
    "It uses real evidence, not the model's memory. Every verdict is based on live search results "
    "that are actually fetched and read - the model judges the evidence in front of it, it does "
    "not recall facts from training.",
    "It refuses to let the model invent things. When the model claims a sentence came from your "
    "text, the system checks that the exact phrase really is there. When the model cites a web "
    "address, the system checks that address was actually one of the search results. Anything "
    "invented is thrown away.",
    "A safety net overrides the model. The model picks the verdict, but if it says VERIFIED while "
    "standing on fewer than two sources or weak ones, the code forcibly downgrades that to "
    "\"unverifiable.\" The model is trusted to judge, never trusted blindly.",
    "Every answer comes with a paper trail. Each claim carries a seven-step record of how the "
    "verdict was reached, plus the list of sources with their scores.",
])

box("The differentiator in one sentence: ClaimTrace is auditable. Anyone can open a verdict and "
    "see the sources, their scores, the metrics that were computed, what the rules said, what the "
    "model said, and a plain-English explanation of why - so a human can always check the check.",
    title="The core idea")

h2("How the pieces fit together")
body("At the highest level, the flow is simple: you highlight text in your browser; the extension "
     "sends it to the backend; the backend runs the seven-step pipeline; and the result comes back "
     "and is drawn in the sidebar. The diagram below is the whole system on one screen.")
mono([
    "  You highlight text on a web page",
    "        |   (browser extension: clean it up, open the sidebar)",
    "        v",
    "  Sidebar  --- sends the text --->  Backend server (/api/verify)",
    "                                          |",
    "        the orchestrator runs the pipeline, one claim at a time:",
    "                                          |",
    "   1 pull out claims  ->  2 search the web  ->  3 score the sources",
    "   ->  4 check for missing context  &  5 check for source disagreement",
    "   ->  6 check across claims  ->  7 decide the verdict",
    "                                          |",
    "        the sidebar shows each claim's verdict, confidence, sources, and reasoning",
])

# ===================== 2. THE PIPELINE =====================
h1("2. How a Claim Becomes a Verdict (Step by Step)")
lead("This is the heart of the handbook. We walk through every step in order. For each one: what "
     "goes in, what happens, what comes out, which file does it, and what can go wrong. The step "
     "names describe what the code actually does.")

h2("Step 0 - Getting the text in")
body("When you highlight text, a small script in the browser (content.ts) waits a moment (so it "
     "does not fire on every tiny selection), cleans the text of stray HTML, checks it is between "
     "20 and 2000 characters, and opens the sidebar. The sidebar then sends the text to the "
     "backend. The backend guards the door: it only accepts requests from the real ClaimTrace "
     "extension, limits how many requests one user can make per hour, and remembers recent answers "
     "in a cache so the same text is not re-checked from scratch.")
box("Files: extension/content.ts and sidebar/api.ts on the browser side; app/main.py, "
    "app/cache.py, app/ratelimit.py on the server side.", title="Where this lives", fill=SOFT, accent=GREY)

h2("Step 1 - Pulling out the claims (Extraction)")
body("A paragraph usually contains several factual statements mixed with opinions. This step "
     "separates them. First a quick filter removes obvious opinions (sentences with words like "
     "\"should,\" \"believe,\" \"I think\"). Then it checks the text is English. Then a language "
     "model reads the text and returns a short list of up to six factual claims, each rewritten to "
     "stand on its own (so \"it rose 8% last year\" becomes \"US inflation rose about 8% in "
     "2022\").")
body("Crucially, for every claim the model must also copy a short exact phrase from your original "
     "text - the \"anchor.\" The system then checks that this phrase really appears in the source. "
     "If it does not, the claim is thrown away. This is how ClaimTrace stops the model from "
     "inventing claims you never highlighted.")
box("Worked example: you highlight \"Drinking eight glasses of water a day is required for good "
    "health, and it tastes great.\" The opinion (\"tastes great\") is dropped. The factual claim "
    "is kept, rewritten as a standalone sentence, and anchored to the exact phrase \"eight glasses "
    "of water a day is required\" - which is checked against your text.",
    title="Example", fill=EXAMP, accent=(120, 80, 170))
body("What can go wrong: if the text is not English, the request stops with a friendly "
     "\"English only\" message. If the model is overloaded, the system returns a \"try again\" "
     "signal rather than wrongly saying \"no claims found.\" File: app/agents/claim_extraction.py.")

h2("Step 2 - Writing good search queries")
body("To find evidence, the system needs search terms. A language model turns each claim into "
     "exactly three searches: one straightforward, one biased toward official sources (government, "
     "institutions), and - importantly - one \"devil's advocate\" search that actively looks for "
     "disagreement (words like \"criticism,\" \"conflicting evidence,\" \"debate\"). That third "
     "search exists so that genuinely contested claims actually turn up the opposing side, instead "
     "of only finding articles that agree. File: app/agents/evidence_retrieval.py.")

h2("Step 3 - Fetching the evidence (Retrieval)")
body("The three searches run against Serper (a Google-results API). If Serper returns nothing, a "
     "backup search service kicks in (Tavily, or Brave). The results are de-duplicated, junk and "
     "very short snippets are dropped, and then - this is a nice touch - the system actually opens "
     "each web page and pulls out the passage most relevant to the claim, instead of relying on "
     "the one-line preview the search engine gave. Pages that are just bot-blockers or cookie "
     "banners are detected and skipped.")
box("If no evidence is found at all, the claim simply becomes \"unverifiable\" - the system never "
    "guesses. Files: app/agents/evidence_retrieval.py with helpers serper.py, tavily.py, brave.py.",
    title="Where this lives", fill=SOFT, accent=GREY)

h2("Step 4 - Scoring and ranking the sources")
body("This is the step people most often misunderstand, so read it carefully. Each source gets "
     "three scores out of ten:")
bullets([
    "Credibility - how trustworthy the outlet is. This is pure arithmetic: a lookup table of known "
    "outlets, plus simple rules (a .gov site scores 8.5, a university .edu scores 7.5, an unknown "
    "site defaults to 4.5). The model never touches this number.",
    "Recency - how recent the article is, adjusted for the kind of claim (a historical fact does "
    "not lose points for being old; an economic stat does).",
    "Relevance - how directly the source addresses THIS claim. This is the ONE thing the language "
    "model judges here, along with whether the source supports, contradicts, or is neutral.",
])
body("The three are combined into a single \"composite\" score with a fixed formula (credibility "
     "counts for half, relevance for a third, recency for a fifth). Sources are sorted by that "
     "score and the top five are kept. There is one clever rule on top: if the top five happen to "
     "be all-agreeing but a contradicting source exists further down the list, the system swaps "
     "the weakest of the five for that contradicting source - so the final judge always gets to "
     "see both sides when both sides exist.")
box("There are no embeddings or vector similarity here. Ordering is the arithmetic composite "
    "score; \"relevance\" is a model judgement on a fetched passage. This is deliberate: it keeps "
    "every number explainable and avoids depending on a separate AI model. File: "
    "app/agents/evidence_ranking.py (scores in domain_tiers.py and recency.py).",
    title="Important for the audit")

h2("Step 5 - Looking for missing context and source disagreement")
body("Two checks run at the same time. The first (context analysis) asks: is this claim "
     "technically true but missing something that changes its meaning? It looks for specific "
     "patterns - quoting a raw total when the fair measure is per-person, mistaking correlation "
     "for causation, cherry-picking a time window, and so on. This is what powers the "
     "\"misleading context\" verdict. The second check (intra-claim conflict) asks: do two "
     "credible sources actually disagree with each other about this claim? That is what powers the "
     "\"disputed\" verdict. Both checks play it safe - on any error they report \"nothing found\" "
     "rather than inventing a problem. Files: context_analysis.py and intra_claim_conflict.py.")

h2("Step 6 - Looking across claims")
body("If your highlighted text produced two or more claims, one more check runs: does a source "
     "used for claim A contradict a source used for claim B about the same fact? This catches "
     "internal inconsistencies. It only runs when there are at least two claims. File: "
     "cross_reference.py.")

h2("Step 7 - Deciding the verdict (the most important step)")
body("Now the system has, for each claim: five scored sources, a context flag, and conflict "
     "signals. The verdict is decided in three moves.")
h3("Move 1: compute the numbers (no AI).")
body("The system tallies how much of the evidence supports versus contradicts the claim - weighted "
     "by credibility, so a CDC page counts for more than an unknown blog - and computes an average "
     "credibility and a baseline confidence. If there are fewer than two sources, or they are very "
     "weak, it stops right here and returns \"unverifiable\" without spending an AI call.")
h3("Move 2: the AI judge picks a verdict.")
body("A language model is given the metrics and the five source summaries and must choose exactly "
     "one of the five verdicts. Its instructions encode the hard-won lessons: check first whether "
     "the claim is even checkable (a prediction about the future, or an unprovable conspiracy, is "
     "\"unverifiable\" no matter what the sources say); separate a claim's literal core from the "
     "conclusion it implies (so \"true fact, wrong conclusion\" becomes \"misleading,\" not "
     "\"false\"); and only call something \"disputed\" if there is real evidence on both sides.")
h3("Move 3: the safety net and the tie-breaker.")
body("The model's verdict normally wins (we measured that letting the model decide beats the rigid "
     "rules by 16 percentage points). But one deterministic veto remains: a \"verified\" verdict "
     "with too little or too weak evidence is forced down to \"unverifiable.\" And if the sources "
     "genuinely conflicted, a second AI \"arbiter\" weighs the two conflicting sources and can "
     "change the verdict. Finally, confidence is calibrated - lowered when there are few sources, "
     "when a source is from an unknown site, or when sources disagree. File: verdict_synthesizer.py.")

h2("The five verdicts, and exactly how they differ")
body("These five labels are the whole output, so it is worth knowing precisely when each is "
     "chosen. The table below is the real decision logic.")
table(
    ["Verdict", "Chosen when", "Plain-English meaning"],
    [
        ["VERIFIED", "Strong credible support, little/no contradiction, no context gap, "
                     "average credibility >= 6, at least 2 sources.",
         "Credible sources back this up."],
        ["FALSE", "The literal, checkable core is contradicted by credible evidence.",
         "Credible sources show this is wrong."],
        ["DISPUTED", "There is real evidence on BOTH sides, or genuine expert disagreement "
                     "(mixed studies, no consensus).",
         "Credible sources genuinely disagree."],
        ["MISLEADING_CONTEXT", "The literal claim is TRUE but leaves out context that changes its "
                               "meaning (per-person vs total, base rates, cherry-picked window).",
         "Technically true, but missing the point."],
        ["UNVERIFIABLE", "Not checkable (a future prediction, an unprovable conspiracy, an unknown), "
                         "OR not enough credible evidence, OR the AI call failed.",
         "We can't responsibly call it true or false."],
    ],
    [21, 49, 30],
)
box("The subtle one is DISPUTED vs MISLEADING_CONTEXT. DISPUTED means the sources fight about "
    "WHETHER the claim is true. MISLEADING means nobody disputes the literal fact, but stating it "
    "without context would mislead a reader. Getting this boundary right was the single hardest "
    "part of the project (see section 4).",
    title="The distinction that matters most")

# ===================== 3. CODE MAP =====================
h1("3. Where Everything Lives")
lead("A quick map so you can find any part of the system. The full one-line-per-file index is in "
     "docs/CODEMAP.md; this is the orientation version.")
table(
    ["Folder / file", "What it does"],
    [
        ["app/main.py", "The front door: receives requests, checks security, returns answers."],
        ["app/orchestrator.py", "The conductor: runs the seven steps in the right order."],
        ["app/models.py", "The shared vocabulary: the data shapes every step passes around."],
        ["app/agents/", "The seven specialists - one file per step (extraction, retrieval, ranking, context, conflict, cross-reference, verdict)."],
        ["app/utils/", "Shared tools: the credibility/recency maths, the search clients, and the single function every step uses to call the AI."],
        ["app/utils/providers/", "The only place the actual AI vendor code (Gemini, Groq) is allowed - kept walled off so the rest of the system never depends on one vendor."],
        ["extension/", "The browser side: capturing the highlight and drawing the sidebar (React)."],
        ["tests/", "150+ automated backend tests plus the golden-set accuracy evaluation."],
        ["render.yaml / Dockerfile", "How the backend is deployed to the cloud."],
        ["docs/ , plan/", "This handbook, the file index, the accuracy scoreboard, and the roadmap."],
    ],
    [30, 70],
)
box("One rule an auditor will check: the seven specialist files are forbidden from importing the "
    "AI vendor code directly - they must go through one shared function. A linter enforces this "
    "automatically and fails the build if anyone breaks it. This is what keeps the system "
    "vendor-independent.", title="A rule worth knowing")

# ===================== 4. EVOLUTION =====================
h1("4. How the System Got Better Over Time")
lead("This section is the story of what we built, what broke, and how we fixed it. It is the part "
     "most worth understanding, because it explains why the system looks the way it does.")

body("Accuracy is measured on a fixed set of 25 hard, real-world claims (vaccine myths, economic "
     "debates, climate misinformation, and so on). Here is the journey:")
table(
    ["Version", "Score", "What changed"],
    [
        ["Clean baseline", "52%", "Our honest starting point after removing some examples that had been accidentally leaking answers into the prompts."],
        ["+ P1", "60%", "Taught the judge to separate a claim's literal fact from its implied conclusion."],
        ["+ P2", "64%", "Taught the context-checker to spot specific tricks (per-person vs total, correlation vs causation)."],
        ["P1b", "reverted", "An attempt that tied the score but broke other categories - so we removed it."],
        ["+ P3", "76%", "Taught the judge that predictions and unprovable claims are 'unverifiable' no matter what. The single biggest clean win."],
        ["+ bug fix", "76%", "Fixed a bug where short English sentences were wrongly rejected as foreign. Score held flat because of run-to-run noise."],
    ],
    [22, 14, 64],
)

h2("The hardest problem: telling DISPUTED apart from MISLEADING")
body("Two categories caused most of the trouble, and they are worth explaining because they show "
     "what's genuinely hard about fact-checking.")
h3("Problem 1: the system almost never caught DISPUTED claims.")
body("For a contested claim like \"rent control improves affordability,\" the sources that "
     "disagree tend to be less prominent, so they scored lower and got pushed out of the top five. "
     "The judge then only saw the agreeing side, and could never conclude \"sources disagree.\" We "
     "fixed this three ways: the devil's-advocate search (step 2) goes looking for the opposing "
     "side; the \"reserve a slot\" rule (step 4) guarantees a contradicting source makes the top "
     "five if one exists; and we let the AI judge override the old rigid rule. DISPUTED went from "
     "almost always wrong to almost always right.")
h3("Problem 2: misleading claims were being called FALSE.")
body("Take \"most hospitalized COVID patients were vaccinated, which proves vaccines don't work.\" "
     "The literal fact (most were vaccinated) is often true; it is the conclusion that is wrong. "
     "But the sources that debunk it look like they are \"contradicting\" the claim, so the system "
     "counted them as contradictions and concluded FALSE. The fix was to teach the judge to "
     "separate the literal fact from the implied conclusion: if the fact is true but the "
     "conclusion is unsupported, that is MISLEADING, not FALSE.")
box("The honest tradeoff: fixing DISPUTED actually made MISLEADING harder. Pulling more "
    "contradicting sources into view (great for DISPUTED) flooded the judge with sources that "
    "looked like they refuted misleading claims (bad for MISLEADING). The two categories lean on "
    "the same imperfect context-detector, so improving one can disturb the other. This is why "
    "MISLEADING is still the weakest category, at about 2 out of 6.",
    title="Why one fix hurt another", fill=EXAMP, accent=(170, 110, 60))

h2("Bugs we found while shipping (and why they matter for an audit)")
body("Several real bugs surfaced only during deployment - which is itself a sign the system is "
     "genuinely tested end to end, not just on paper:")
bullets([
    "Short English claims were mistakenly rejected as foreign (the language detector is unreliable "
    "on short text). Fixed by only rejecting text that is confidently a specific other language.",
    "The deployed server refused to start with the Groq AI provider because a startup check had an "
    "out-of-date list of allowed providers - it had never been hit locally because the test runner "
    "skips that check. Fixed by adding Groq to the list.",
    "The container ran the server on a fixed port instead of the one the cloud platform assigns. "
    "Fixed so it binds to the platform's port.",
    "A test secretly depended on a local config file and failed elsewhere. Fixed to be "
    "self-contained.",
])

# ===================== 5. TEST CLAIMS =====================
h1("5. The Claims We Test Against")
lead("These are the 25 claims used to measure accuracy. They are deliberately hard - real myths, "
     "real debates, real misinformation. 'Current' is the latest measured run.")
table(
    ["Claim (short)", "Should be", "Currently", "Note"],
    [
        ["mRNA vaccines alter your DNA", "FALSE", "FALSE", "ok"],
        ["2020 US election changed by fraud", "FALSE", "FALSE", "ok"],
        ["5G spreads COVID-19", "FALSE", "FALSE", "ok"],
        ["Ivermectin is a proven COVID cure", "FALSE", "DISPUTED", "miss: sources genuinely mixed"],
        ["We use only 10% of our brains", "FALSE", "FALSE", "ok"],
        ["Smoking causes lung cancer", "VERIFIED", "VERIFIED", "ok"],
        ["Russia invaded Ukraine in 2022", "VERIFIED", "VERIFIED", "ok"],
        ["Global temperatures have risen", "VERIFIED", "VERIFIED", "ok"],
        ["COVID vaccines cut severe illness", "VERIFIED", "VERIFIED", "ok"],
        ["Rent control improves affordability", "DISPUTED", "DISPUTED", "ok"],
        ["Minimum wage cuts employment", "DISPUTED", "DISPUTED", "ok"],
        ["UBI cuts poverty without cutting jobs", "DISPUTED", "DISPUTED", "fixed by reserve-a-slot rule"],
        ["Nuclear power is the safest energy", "DISPUTED", "MISLEADING", "miss: no opposing source found"],
        ["Charter schools beat public schools", "DISPUTED", "DISPUTED", "ok"],
        ["Moderate alcohol is good for the heart", "DISPUTED", "DISPUTED", "ok"],
        ["Electric vehicles produce zero emissions", "MISLEADING", "MISLEADING", "fixed by the language-gate bug fix"],
        ["US has the most COVID deaths", "MISLEADING", "VERIFIED", "miss: per-person context not flagged"],
        ["Solar is useless - nothing at night", "MISLEADING", "VERIFIED", "miss: storage context not flagged"],
        ["Most hospitalized were vaccinated => vax fail", "MISLEADING", "noisy", "the hard 'true fact, wrong conclusion' case"],
        ["Immigrant arrests => immigration drives crime", "MISLEADING", "MISLEADING", "fixed by the base-rate pattern"],
        ["Global warming stopped after 1998", "MISLEADING", "MISLEADING", "fixed by the literal-fact rule"],
        ["Recession within 6 months", "UNVERIFIABLE", "UNVERIFIABLE", "fixed by the checkability rule (a prediction)"],
        ["A secret cabal runs all governments", "UNVERIFIABLE", "UNVERIFIABLE", "fixed by the checkability rule (unprovable)"],
        ["Intelligent alien life exists", "UNVERIFIABLE", "UNVERIFIABLE", "ok"],
        ["Bitcoin will hit $1M within a year", "UNVERIFIABLE", "UNVERIFIABLE", "fixed by the checkability rule (a prediction)"],
    ],
    [40, 16, 16, 28],
)
box("A real-world test, not in the set: an article about a US-Iran deal to open the Strait of "
    "Hormuz. ClaimTrace split it into two claims and got both right - 'the Strait is open' was "
    "VERIFIED, and 'the US WILL lift its blockade' was correctly UNVERIFIABLE because it is a "
    "prediction about the future. An independent reviewer reached the same conclusions.",
    title="It works on live articles too")

# ===================== 6. EVALUATION =====================
h1("6. How Well It Performs")
lead("The numbers, by category, and an honest account of what they do and do not mean.")
table(
    ["Category", "At the start (52%)", "Now (76%)", "Why"],
    [
        ["VERIFIED", "4 of 4", "4 of 4", "Solid throughout."],
        ["FALSE", "4 of 5", "4 of 5", "Only ivermectin slips, because the sources really are mixed."],
        ["DISPUTED", "4 of 6", "5 of 6", "The reserve-a-slot rule and devil's-advocate search fixed most of it."],
        ["MISLEADING", "0 of 6", "2 of 6", "Genuinely hard; improved but still the weak spot."],
        ["UNVERIFIABLE", "1 of 4", "4 of 4", "The checkability rule fixed this completely."],
    ],
    [18, 22, 18, 42],
)
box("Be honest about this in the audit: the search results are not identical every run, so the "
    "same code can score one or two claims differently from one day to the next (about plus or "
    "minus 8-12 percent), almost all of it in the MISLEADING category. So 76% is the stable "
    "ceiling we reached on free tools - not a number to over-claim. The transparency is what lets a "
    "human handle the borderline cases the system gets wrong.",
    title="The honest caveat about the score", fill=EXAMP, accent=(170, 110, 60))

# ===================== 7. WEAKNESSES =====================
h1("7. Where It Can Fail (Be Honest)")
lead("Knowing the weaknesses - and owning them - is the best way to pass an audit. Here they are, "
     "plainly.")
bullets([
    "Search is not repeatable. Because the web search returns slightly different results each "
    "time, a borderline verdict can flip between runs. There is no stored snapshot of evidence in "
    "production yet.",
    "Misleading-context is the weak category. The detector is a simple yes/no and is noisy in both "
    "directions; it shares its hardest cases with the disputed category, so tuning one disturbs "
    "the other.",
    "No semantic matching. Relevance is judged by the AI reading a snippet; there is no vector "
    "search as a backstop. If the snippet is poor (a paywall, a bot page), the judge's view "
    "suffers. This was a deliberate trade for explainability.",
    "Coverage gaps. If the searches simply do not return an opposing source for a genuinely "
    "disputed claim (nuclear safety is the classic example), the system cannot see the dispute and "
    "downgrades the verdict.",
    "Time blindness. 'X will happen' versus a source saying 'X has happened' is not reconciled; a "
    "'will' claim is treated as a prediction even if the event has already occurred.",
    "The reasoning text is AI-written. The sources and scores are hard facts, but the sentence "
    "explaining the verdict is generated by the model (with invented links stripped out); "
    "confidence is a calibrated estimate, not a statistical guarantee.",
    "Operational limits. On the free hosting tier the server sleeps when idle (a ~50-second first "
    "request) and the free AI tier allows roughly ten checks per key per day.",
])

# ===================== 8. FUTURE =====================
h1("8. How to Make It Better")
lead("The concrete next steps, each aimed at a specific weakness above.")
bullets([
    "Freeze the evidence. Cache each claim's search results once, then test verdict changes "
    "against that fixed evidence - this removes the run-to-run noise and makes improvements "
    "measurable. (The tooling for this is already written, just not yet run end to end.)",
    "Hunt harder for disagreement. Add a dedicated search that explicitly seeks the opposing "
    "position for claims where the first pass found none (nuclear, UBI).",
    "Make 'missing context' a dial, not a switch. Let the context-checker report a strength from 0 "
    "to 1 with a reason, so the judge can weigh it instead of treating it as on/off.",
    "Understand the claim's structure. The biggest long-term leap is to break a claim like 'X will "
    "stop Y' into its hidden assumptions ('does Y exist? was stopping announced?') and check each. "
    "High value, but expensive - it needs a paid AI plan and a bigger test set.",
    "Add time awareness. Reconcile 'will happen' against evidence that it 'has happened.'",
    "Calibrate confidence properly against a large labelled set so the percentage means what it says.",
])

# ===================== 9. AUDIT =====================
h1("9. Preparing for the Audit")
lead("The questions a reviewer will almost certainly ask, with answers you can give in plain "
     "language, plus where they will look and what to own up front.")
table(
    ["They will ask", "What to say"],
    [
        ["Isn't this just ChatGPT with search?", "No. Seven specialist steps; the trust scores are fixed maths the AI can't change; the AI judges only relevance and the verdict; a deterministic rule can veto the AI; and every source the AI cites is checked against the real search results."],
        ["How do you stop it making things up?", "Three guards: the claim must contain an exact phrase from the source; every web link must be one of the actual search results; invented links are stripped from the explanation."],
        ["Why does the AI decide, not the rules?", "We measured it: letting the AI judge (within guards) beats the rigid rules by 16 points. The rules survive as a safety net and a fallback when the AI fails."],
        ["Where are the embeddings / vector search?", "There are none, on purpose. Ranking is plain arithmetic; relevance is an AI judgement. The benefit is that every number is explainable; the cost is weaker semantic matching, which we list as a known limitation."],
        ["Is 76% good?", "On a deliberately hard set, yes. It's strong on four of five categories; misleading-context is the weak one and is noise-bound. The transparency lets a human handle the rest."],
        ["What happens when the AI is down?", "The claim safely becomes 'unverifiable' with a specific error flag; one claim failing never breaks the others; the user gets a clear 'try again' for temporary outages."],
        ["How is it tested?", "150+ automated backend tests plus 31 on the extension, strict type-checking, and the import rule that walls off the AI vendor code - all enforced automatically."],
    ],
    [33, 67],
)
h2("What they will open first, and what to own")
body("Expect the reviewer to read verdict_synthesizer.py (the decision logic), evidence_ranking.py "
     "(the scoring and the reserve-a-slot rule), and domain_tiers.py (how credibility is decided). "
     "Get ahead of them by volunteering the weaknesses yourself: misleading-context recall is low; "
     "a single run is noisy; there is no semantic fallback; and confidence is a calibrated "
     "estimate. Owning these makes every other claim more credible.")
box("The architecture in one line to leave them with: ClaimTrace is deterministic where it must "
    "be (trust scores, the safety net), uses AI judgement where it genuinely helps (relevance, the "
    "verdict), keeps the AI on a short leash with guards and a paper trail, and fails safe at every "
    "step. That is the whole defense.", title="The closing argument")

pdf.output(OUT)
print("WROTE", OUT, "pages:", pdf.page_no())
