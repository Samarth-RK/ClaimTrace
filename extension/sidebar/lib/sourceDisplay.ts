// Step 1 (transparency display) — pure, deterministic helpers over already-computed
// source data. No LLM, no network; just presents what the backend produced.

import type { RankedSource } from "../types";

export interface RoleTally {
  supporting: number;
  contradicting: number;
  neutral: number;
}

/** Count how many top sources support / contradict / are neutral on the claim. */
export function tallyRoles(sources: RankedSource[]): RoleTally {
  const t: RoleTally = { supporting: 0, contradicting: 0, neutral: 0 };
  for (const s of sources) {
    if (s.role === "SUPPORTING") t.supporting++;
    else if (s.role === "CONTRADICTING") t.contradicting++;
    else t.neutral++;
  }
  return t;
}

/** Map a 0–10 credibility score to a coarse tier word (display-only; mirrors the
 *  backend's domain-credibility bands). */
export function credibilityTier(score: number): "high" | "medium" | "low" | "very low" {
  if (score >= 8) return "high";
  if (score >= 6) return "medium";
  if (score >= 4) return "low";
  return "very low";
}

/** A short caveat about a source's recency, or null when it's fine to omit. */
export function recencyCaveat(s: RankedSource): string | null {
  if (s.recency_estimated) return "undated";
  if (s.recency_score < 5) return "dated";
  return null;
}
