// §5.2, FR-35 — top-level retry when all claims fail

import { describe, it, expect } from "vitest";
import { allClaimsFailedMessage } from "../resultState";
import type { ClaimVerdict } from "../../types";

function v(error_flag: string | null): ClaimVerdict {
  return {
    claim_id: Math.random().toString(),
    claim_text: "x",
    verdict: "UNVERIFIABLE",
    confidence: 0,
    verdict_rule: "",
    reasoning_chain: {
      step_extraction: "", step_retrieval: "", step_ranking: "",
      step_context: "", step_conflict: "", step_metrics: "",
      step_verdict: "", arbiter_note: null,
    },
    sources: [],
    context_gap: null,
    error_flag,
  };
}

describe("FR-35 allClaimsFailedMessage", () => {
  it("returns null when no verdicts", () => {
    expect(allClaimsFailedMessage([])).toBeNull();
  });

  it("returns null when at least one claim succeeded", () => {
    expect(allClaimsFailedMessage([v("timeout"), v(null)])).toBeNull();
  });

  it("returns the timeout message when every claim timed out (§5.2)", () => {
    expect(allClaimsFailedMessage([v("timeout"), v("timeout")])).toBe(
      "Verification timed out — please try again."
    );
  });

  it("returns the generic message when all failed with mixed flags", () => {
    expect(allClaimsFailedMessage([v("timeout"), v("source_error")])).toBe(
      "We couldn't verify any of these claims — please try again."
    );
  });
});
