"""Generate the verdict-taxonomy study PDF (docs/ClaimTrace_Verdict_Taxonomy.pdf).

One-off study artifact. Safe to delete this script and the PDF afterward.
Run: .venv/Scripts/python.exe scripts/gen_taxonomy_pdf.py
"""

from fpdf import FPDF

OUT = "docs/ClaimTrace_Verdict_Taxonomy.pdf"

# (style, text). styles: title, h1, h2, body, bullet, space
BLOCKS = [
    ("title", "Claim-Verification Taxonomy - A Study Guide"),
    ("body", "Five verdict classes from first principles: VERIFIED, FALSE, "
             "MISLEADING_CONTEXT, DISPUTED, UNVERIFIABLE. Focused on how they differ "
             "in real decision-making."),
    ("space", ""),

    ("h1", "1. Definitions"),
    ("h2", "VERIFIED"),
    ("body", "The claim AS LITERALLY STATED is supported by credible evidence and not "
             "meaningfully contradicted, with no material missing context. Pattern: strong "
             "agreement among high-credibility sources. Unique: the only label asserting the "
             "claim is both TRUE and FAIRLY FRAMED."),
    ("h2", "FALSE"),
    ("body", "The claim's LITERAL CORE is contradicted by credible evidence. Pattern: strong "
             "credible contradiction, little support. Unique: the statement itself is wrong - "
             "not merely the framing."),
    ("h2", "MISLEADING_CONTEXT"),
    ("body", "The literal statement is true (or partly true) but omits/distorts context so a "
             "reasonable reader concludes something false. Pattern: sources CONFIRM the fact but "
             "add context that flips interpretation (missing base rate, cherry-picked window, "
             "correlation-as-causation). Unique: truth value is 'true-ish'; the FRAMING is the problem."),
    ("h2", "DISPUTED"),
    ("body", "Credible parties GENUINELY DISAGREE on whether the claim is true; no settled "
             "consensus. Pattern: credible, roughly balanced evidence on BOTH sides. Unique: the "
             "disagreement is real and unresolved - not framing, not lack of evidence."),
    ("h2", "UNVERIFIABLE"),
    ("body", "Insufficient credible evidence to decide, or the claim is not checkable. Pattern: "
             "too few/weak sources, no relevant evidence, or a prediction/private/unfalsifiable "
             "claim. Unique: a statement about OUR EVIDENCE, not the claim's truth - 'we can't "
             "tell', not 'it's complicated'."),
    ("space", ""),

    ("h1", "2. Boundary Distinctions"),
    ("h2", "VERIFIED vs MISLEADING_CONTEXT"),
    ("body", "Both have a true core; the question is whether the framing deceives. Ex: 'Crime rose "
             "20% last year' -> VERIFIED if that's the honest picture; MISLEADING if 20% only "
             "because the prior year was a pandemic low and the 5-year trend is flat."),
    ("h2", "FALSE vs MISLEADING_CONTEXT"),
    ("body", "Is the LITERAL statement wrong (FALSE) or right-but-framed-to-deceive (MISLEADING)? "
             "Ex: 'Vaccinated people die of COVID' -> literally true, implies vaccines fail -> "
             "MISLEADING. 'Vaccines give you COVID' -> literally wrong -> FALSE."),
    ("h2", "DISPUTED vs MISLEADING_CONTEXT"),
    ("body", "DISPUTED: experts disagree on the FACT. MISLEADING: the fact isn't disputed, only "
             "the FRAMING is. Ex: 'Moderate drinking is good for your heart' -> studies genuinely "
             "conflict -> DISPUTED. 'Red wine has heart-healthy antioxidants' -> true but omits "
             "dose/alcohol-harm reality -> MISLEADING."),
    ("h2", "DISPUTED vs UNVERIFIABLE"),
    ("body", "Presence vs absence of evidence. DISPUTED: lots of credible evidence pointing BOTH "
             "ways. UNVERIFIABLE: not enough to point ANYWHERE. Ex: 'Minimum-wage hikes cost jobs' "
             "-> mountains of conflicting studies -> DISPUTED. 'My town's cafe boosted local "
             "employment' -> no data exists -> UNVERIFIABLE."),
    ("h2", "VERIFIED vs UNVERIFIABLE"),
    ("body", "Both lack contradiction; the bar is EVIDENCE SUFFICIENCY. Ex: 'Water boils at 100C "
             "at sea level' -> abundant authority -> VERIFIED. 'This startup will be profitable "
             "next quarter' -> plausible, no evidence -> UNVERIFIABLE."),
    ("space", ""),

    ("h1", "3. Tradeoffs (improving one class hurts another)"),
    ("bullet", "Broaden DISPUTED -> eats VERIFIED & FALSE: fringe/low-quality dissent counts as "
               "'real disagreement', so settled facts get downgraded (over-sensitivity to a single "
               "contradicting source)."),
    ("bullet", "Broaden MISLEADING -> eats VERIFIED (every true claim 'omits something') and FALSE "
               "(false-core claims get softened). Hardest to bound - almost everything omits some context."),
    ("bullet", "Make FALSE stricter -> false claims leak into MISLEADING (true-premise/false-conclusion) "
               "or UNVERIFIABLE. Fewer false alarms, more misses."),
    ("bullet", "Narrow UNVERIFIABLE -> forces commitment on thin evidence, inflating the other classes "
               "with low-confidence guesses. Trades honesty for coverage."),
    ("bullet", "Rule of thumb: UNVERIFIABLE is the safe sink. Narrowing it pushes errors into the "
               "substantive classes; widening it makes you safe but useless."),
    ("space", ""),

    ("h1", "4. Decision Flow (reasoning order)"),
    ("bullet", "1. Checkable? Falsifiable, specific, evidence could exist? If no -> UNVERIFIABLE."),
    ("bullet", "2. Enough credible evidence? If no -> UNVERIFIABLE."),
    ("bullet", "3. Is the literal core contradicted (with little support)? If yes -> FALSE."),
    ("bullet", "4. Do credible sources genuinely disagree on the fact? If yes -> DISPUTED."),
    ("bullet", "5. Literal core true BUT framing omits context that flips meaning? If yes -> MISLEADING_CONTEXT."),
    ("bullet", "6. Else -> VERIFIED."),
    ("body", "Two pivots: check EVIDENCE SUFFICIENCY before truth, and separate 'is the literal "
             "statement true?' from 'is the framing honest?'. That separation is what most systems get wrong."),
    ("space", ""),

    ("h1", "5. Guardrails (when to AVOID a class)"),
    ("bullet", "Avoid VERIFIED when support is thin/low-credibility or any material context is missing."),
    ("bullet", "Avoid FALSE when the literal core is actually true and only the implication is wrong "
               "(-> MISLEADING), or contradiction is from weak sources."),
    ("bullet", "Avoid DISPUTED when disagreement is fringe-vs-consensus, or it's one-sided + missing "
               "context (-> MISLEADING), or evidence is thin (-> UNVERIFIABLE). Controversial topic != disputed fact."),
    ("bullet", "Avoid MISLEADING when you can't name the SPECIFIC missing context, or the literal core "
               "is false (-> FALSE)."),
    ("bullet", "Avoid UNVERIFIABLE when evidence exists but merely conflicts (-> DISPUTED)."),
    ("body", "Misclassification seams: weak dissent -> false DISPUTED; true-premise/false-conclusion "
             "-> wrongly FALSE; silent context-detector -> MISLEADING collapses into VERIFIED."),
    ("space", ""),

    ("h1", "6. Confidence Behavior"),
    ("bullet", "VERIFIED / FALSE: confidence scales with credibility x agreement; high when many "
               "authoritative sources align."),
    ("bullet", "DISPUTED: confidence is about the DISAGREEMENT being real, not a truth value. You can "
               "be highly confident something is DISPUTED."),
    ("bullet", "MISLEADING_CONTEXT: two-part - confident the literal fact is TRUE and confident the "
               "missing context CHANGES interpretation. Weak on either -> not MISLEADING."),
    ("bullet", "UNVERIFIABLE: confidence is about ABSENCE. Express as 'low evidence sufficiency', not a "
               "high truth %. A confident-looking meter here is a lie."),
    ("body", "General: confidence should track EVIDENCE (quantity + credibility + agreement), never the "
             "model's fluency. Split 'how good is the evidence' from 'how much sources agree' - they "
             "behave differently per class."),
    ("space", ""),

    ("h1", "7. Taxonomy Weaknesses"),
    ("bullet", "No notion of DEGREE. 'Half true / mostly true' gets crammed into MISLEADING or DISPUTED "
               "(PolitiFact uses a 6-point scale for this reason)."),
    ("bullet", "No TIME dimension. 'Was true, now outdated' has no home; looks wrongly VERIFIED/FALSE."),
    ("bullet", "DISPUTED <-> MISLEADING is a continuum, not a line - many claims are genuinely both."),
    ("bullet", "UNVERIFIABLE overloads three things: no-evidence-yet, unfalsifiable-in-principle, and "
               "private/unknowable - each needs a different user action."),
    ("bullet", "No scope/quantifier handling - 'always/never' claims that are usually-but-not-always true."),
    ("body", "Takeaway: the 5 labels are a sound MVP, but reality has DEGREES and TIME. The honest fix "
             "is not more labels - it's strong EXPLANATIONS + well-behaved CONFIDENCE (also the product "
             "differentiator)."),
]


def render() -> None:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_margins(18, 16, 18)
    for style, text in BLOCKS:
        if style == "title":
            pdf.set_font("Helvetica", "B", 17)
            pdf.multi_cell(0, 8, text, new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
        elif style == "h1":
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 13)
            pdf.multi_cell(0, 7, text, new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
        elif style == "h2":
            pdf.set_font("Helvetica", "B", 11)
            pdf.multi_cell(0, 6, text, new_x="LMARGIN", new_y="NEXT")
        elif style == "bullet":
            pdf.set_font("Helvetica", "", 10)
            pdf.multi_cell(0, 5.4, "- " + text, new_x="LMARGIN", new_y="NEXT")
        elif style == "space":
            pdf.ln(2)
        else:  # body
            pdf.set_font("Helvetica", "", 10)
            pdf.multi_cell(0, 5.4, text, new_x="LMARGIN", new_y="NEXT")
    pdf.output(OUT)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    render()
