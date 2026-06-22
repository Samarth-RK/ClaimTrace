// §FR-30, FR-31, FR-34, AC-18, AC-23 — Claim card: status pill, plain-English
// meaning, two-axis confidence, evidence tally, and the analysis disclosure.

import type { ClaimVerdict } from "../types";
import { StatusPill } from "./StatusPill";
import { ReasoningPanel } from "./ReasoningPanel";
import { ConfidenceMeter } from "./ConfidenceMeter";
import { ErrorCard } from "./ErrorCard";
import { tallyRoles } from "../lib/sourceDisplay";
import { verdictSummary } from "../lib/verdictSummary";

export function ClaimCard({
  verdict,
  index,
}: {
  verdict: ClaimVerdict;
  index?: number;
}) {
  if (verdict.error_flag) {
    return <ErrorCard verdict={verdict} />;
  }

  const avgCred =
    verdict.sources.length > 0
      ? verdict.sources.reduce((s, src) => s + src.composite_score, 0) /
        verdict.sources.length
      : null;
  const tally = verdict.sources.length > 0 ? tallyRoles(verdict.sources) : null;
  const meaning = verdictSummary(verdict.verdict, verdict.context_gap, verdict.error_flag);

  return (
    <article className="ct-card" aria-label={`Claim ${index ?? ""}: ${verdict.verdict}`}>
      <div className="ct-card-body">
        <div className="ct-claim-status-row">
          <StatusPill verdict={verdict.verdict} errorFlag={verdict.error_flag} />
          {index !== undefined && (
            <span className="ct-claim-num" aria-hidden="true">
              {String(index).padStart(2, "0")}
            </span>
          )}
        </div>
        <p className="ct-claim-text">{verdict.claim_text}</p>
        <p className="ct-verdict-meaning">{meaning}</p>
        {verdict.verdict !== "UNVERIFIABLE" && <ConfidenceMeter verdict={verdict} />}
      </div>
      <div className="ct-detail-block">
        {verdict.sources.length > 0 && (
          <div className="ct-detail-kv">
            <span className="ct-dk">Sources checked</span>
            <span className="ct-dv">
              {verdict.sources.length}
              {avgCred !== null ? ` · avg reliability ${avgCred.toFixed(1)}/10` : ""}
            </span>
          </div>
        )}
        {tally && (
          <div className="ct-detail-kv">
            <span className="ct-dk">Evidence</span>
            <span
              className="ct-dv ct-tally"
              aria-label={`${tally.supporting} supporting, ${tally.contradicting} contradicting, ${tally.neutral} neutral sources`}
            >
              <span className="ct-tally-seg" data-role="SUPPORTING">
                {tally.supporting} support
              </span>
              <span className="ct-tally-seg" data-role="CONTRADICTING">
                {tally.contradicting} contradict
              </span>
              <span className="ct-tally-seg" data-role="NEUTRAL">
                {tally.neutral} neutral
              </span>
            </span>
          </div>
        )}
        <ReasoningPanel verdict={verdict} />
      </div>
    </article>
  );
}
