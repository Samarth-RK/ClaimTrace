// §FR-30, FR-31, FR-34, AC-18, AC-23 — One card per claim; routes errored claims to ErrorCard

import type { ClaimVerdict } from "../types";
import { VerdictBadge } from "./VerdictBadge";
import { ConfidenceMeter } from "./ConfidenceMeter";
import { ReasoningPanel } from "./ReasoningPanel";
import { ErrorCard } from "./ErrorCard";
import { verdictSummary } from "../lib/verdictSummary";

export function ClaimCard({ verdict }: { verdict: ClaimVerdict }) {
  if (verdict.error_flag) {
    return <ErrorCard verdict={verdict} />;
  }

  const summary = verdictSummary(verdict.verdict, verdict.context_gap, verdict.error_flag);

  return (
    <article className="ct-card" aria-label={`Claim verdict: ${verdict.verdict}`}>
      <div className="ct-card-head">
        <p className="ct-claim-text">{verdict.claim_text}</p>
        <div className="ct-row">
          <VerdictBadge verdict={verdict.verdict} />
          <ConfidenceMeter confidence={verdict.confidence} />
        </div>
        <p className="ct-summary">{summary}</p>
      </div>
      <ReasoningPanel verdict={verdict} />
    </article>
  );
}
