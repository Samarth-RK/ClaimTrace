// Phase A (intuitive transparency) — turns raw pipeline numbers into plain-English
// explanations a non-technical reader can follow. Pure + deterministic: it only
// re-presents data the backend already produced (sources, roles, scores, verdict).
// No LLM, no network.

import type { ClaimVerdict } from "../types";
import { tallyRoles } from "./sourceDisplay";
import { verdictSummary } from "./verdictSummary";

/** Average composite (0–10) of a claim's sources, or 0 when there are none. */
export function avgComposite(verdict: ClaimVerdict): number {
  const n = verdict.sources.length;
  if (!n) return 0;
  return verdict.sources.reduce((s, x) => s + x.composite_score, 0) / n;
}

export interface ConfidenceDrivers {
  /** Backend's calibrated confidence, 0–1 — the headline number. */
  overall: number;
  /** How strong/relevant the sources are, 0–1 (avg composite ÷ 10). */
  quality: number;
  /** How much the sources agree — mirrors the backend agreement_factor. */
  agreement: { factor: number; label: "Strong" | "Mixed" | "Weak" | "—" };
}

/**
 * Decompose the displayed confidence into the two drivers that produced it.
 * Mirrors the backend formula `confidence = (avg_credibility/10) × agreement_factor`
 * (CLAUDE.md §key-metrics) so the breakdown is faithful, not decorative.
 */
export function confidenceDrivers(verdict: ClaimVerdict): ConfidenceDrivers {
  const n = verdict.sources.length;
  const tally = tallyRoles(verdict.sources);
  const contradictionScore = n ? tally.contradicting / n : 0;

  let factor: number;
  let label: ConfidenceDrivers["agreement"]["label"];
  if (n === 0) {
    factor = 0;
    label = "—";
  } else if (tally.contradicting === 0) {
    factor = 1.0;
    label = "Strong";
  } else if (contradictionScore > 0.5) {
    factor = 0.3;
    label = "Weak";
  } else {
    factor = 0.6;
    label = "Mixed";
  }

  return {
    overall: Math.max(0, Math.min(1, verdict.confidence)),
    quality: Math.max(0, Math.min(1, avgComposite(verdict) / 10)),
    agreement: { factor, label },
  };
}

/**
 * Is this UNVERIFIABLE because the claim isn't checkable (a prediction / unfalsifiable
 * assertion the LLM judge declined to rate), rather than because evidence was thin?
 *
 * Mirrors the backend (verdict_synthesizer.py): the "insufficient evidence" fast-path
 * fires ONLY when n < 2 OR avg_credibility < 4.0. So a UNVERIFIABLE verdict that still
 * has >= 2 reasonable sources came from the LLM checkability gate, not from a lack of
 * evidence — and we must explain it differently (otherwise we say "no evidence" while
 * showing supporting sources).
 */
export function isNotCheckable(verdict: ClaimVerdict): boolean {
  return (
    verdict.verdict === "UNVERIFIABLE" &&
    verdict.sources.length >= 2 &&
    avgComposite(verdict) >= 4.0
  );
}

/** Plain-English meaning of the verdict, with the not-checkable case handled honestly. */
export function claimMeaning(verdict: ClaimVerdict): string {
  if (isNotCheckable(verdict)) {
    return (
      "We can't fact-check this one yet — for example a prediction about the future or a " +
      "claim that can't be proven — so we're not rating it true or false, even though " +
      "related reporting exists."
    );
  }
  return verdictSummary(verdict.verdict, verdict.context_gap, verdict.error_flag);
}

export interface AnalysisStep {
  label: string;
  body: string;
}

/** A plain-language word for a 0–10 reliability score. */
function reliabilityWord(score: number): string {
  if (score >= 8) return "very reliable";
  if (score >= 6) return "fairly reliable";
  if (score >= 4) return "mixed reliability";
  return "weak";
}

/**
 * Build the "How we checked this" narrative — one friendly step per stage of the
 * pipeline, derived from structured data so it's always readable (never a raw
 * metrics dump). This is what a user sees; the raw reasoning_chain stays available
 * separately under "Technical details" for auditors.
 */
export function analysisSteps(verdict: ClaimVerdict): AnalysisStep[] {
  const n = verdict.sources.length;
  const tally = tallyRoles(verdict.sources);
  const avg = avgComposite(verdict);
  const steps: AnalysisStep[] = [];

  // 1 — what evidence turned up
  if (n === 0) {
    steps.push({
      label: "Evidence we found",
      body: "We couldn't find enough credible sources to check this claim.",
    });
  } else {
    const parts: string[] = [];
    if (tally.supporting) parts.push(`${tally.supporting} backed it up`);
    if (tally.contradicting) parts.push(`${tally.contradicting} pushed back`);
    if (tally.neutral) parts.push(`${tally.neutral} stayed neutral`);
    steps.push({
      label: "Evidence we found",
      body: `We weighed ${n} ${n === 1 ? "source" : "sources"}: ${parts.join(", ")}.`,
    });
  }

  // 2 — how trustworthy those sources are
  if (n > 0) {
    steps.push({
      label: "How reliable the sources are",
      body: `On average they scored ${avg.toFixed(1)} out of 10 (${reliabilityWord(avg)}). ` +
        `The score rewards trusted outlets, on-topic results and recent reporting.`,
    });
  }

  // 3 — do they agree?
  if (n > 0) {
    if (tally.supporting > 0 && tally.contradicting > 0) {
      steps.push({
        label: "Do the sources agree?",
        body: "Credible sources disagree here — that genuine split lowers our confidence.",
      });
    } else {
      steps.push({
        label: "Do the sources agree?",
        body: "The sources broadly point the same way.",
      });
    }
  }

  // 4 — missing context (the MISLEADING_CONTEXT signal in plain words)
  steps.push({
    label: "Is any context missing?",
    body: verdict.context_gap ?? "No important context was found to be missing.",
  });

  // 5 — what the verdict means (not-checkable UNVERIFIABLE explained honestly)
  steps.push({
    label: "What this means",
    body: claimMeaning(verdict),
  });

  return steps;
}
