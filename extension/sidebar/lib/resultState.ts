// §5.2, FR-35 — when EVERY claim failed, the sidebar shows a single top-level
// retry instead of N per-claim error cards. Per-claim failures still return a 200
// (each verdict UNVERIFIABLE with an error_flag), so this is derived client-side.

import type { ClaimVerdict } from "../types";

/**
 * Returns the top-level message to show when all claims failed, or null when the
 * normal ClaimCard list should render. "All claims time out" (§5.2) yields the
 * timeout message; any other all-failed mix yields a generic retry message.
 */
export function allClaimsFailedMessage(verdicts: ClaimVerdict[]): string | null {
  if (verdicts.length === 0 || !verdicts.every((v) => v.error_flag)) {
    return null;
  }
  const allTimeout = verdicts.every((v) => v.error_flag === "timeout");
  return allTimeout
    ? "Verification timed out — please try again."
    : "We couldn't verify any of these claims — please try again.";
}
