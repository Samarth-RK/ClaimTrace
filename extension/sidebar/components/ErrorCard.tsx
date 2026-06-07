// §FR-34, AC-18, AC-23 — Per-claim error card; does not hide sibling claims

import type { ClaimVerdict } from "../types";

const FLAG_MESSAGES: Record<string, string> = {
  timeout: "Verification timed out for this claim.",
  source_error: "Search was unavailable for this claim.",
  llm_parse_error: "The analysis could not be parsed for this claim.",
  llm_validation_error: "The analysis failed validation for this claim.",
  llm_unavailable: "The analysis service was unavailable for this claim.",
};

export function ErrorCard({ verdict }: { verdict: ClaimVerdict }) {
  const flag = verdict.error_flag ?? "unknown";
  const message = FLAG_MESSAGES[flag] ?? "This claim could not be verified.";
  return (
    <article className="ct-error-card" aria-label="Claim could not be verified">
      <div role="alert">
        <p className="ct-claim-text">{verdict.claim_text}</p>
        <p className="ct-summary">{message}</p>
        <span className="ct-error-flag">{flag}</span>
      </div>
    </article>
  );
}
