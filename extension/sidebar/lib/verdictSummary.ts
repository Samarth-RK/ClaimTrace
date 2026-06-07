// §FR-30 — Client-side derivation of one-sentence verdict summary (no backend field)

import type { Verdict } from "../types";

export function verdictSummary(
  verdict: Verdict,
  contextGap: string | null,
  errorFlag: string | null,
): string {
  if (errorFlag) {
    return "This claim could not be verified due to a processing issue.";
  }
  switch (verdict) {
    case "VERIFIED":
      return "Credible sources support this claim.";
    case "FALSE":
      return "Credible sources contradict this claim.";
    case "DISPUTED":
      return "Credible sources disagree about this claim.";
    case "MISLEADING_CONTEXT":
      return contextGap ?? "This claim is technically accurate but materially incomplete.";
    case "UNVERIFIABLE":
      return "There is not enough credible evidence to reach a verdict.";
  }
}

export const VERDICT_LABEL: Record<Verdict, string> = {
  VERIFIED: "Verified",
  FALSE: "False",
  DISPUTED: "Disputed",
  MISLEADING_CONTEXT: "Misleading",
  UNVERIFIABLE: "Unverifiable",
};
