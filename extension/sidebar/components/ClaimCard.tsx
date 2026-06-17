// §FR-30, FR-31, FR-34, AC-18, AC-23 — v8 card layout: status pill, claim num, conf bar, detail block

import type { ClaimVerdict } from "../types";
import { StatusPill } from "./StatusPill";
import { ReasoningPanel } from "./ReasoningPanel";
import { ErrorCard } from "./ErrorCard";
import { tallyRoles } from "../lib/sourceDisplay";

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

  const pct = Math.round(Math.max(0, Math.min(1, verdict.confidence)) * 100);
  const avgCred =
    verdict.sources.length > 0
      ? verdict.sources.reduce((s, src) => s + src.composite_score, 0) /
        verdict.sources.length
      : null;
  const tally = verdict.sources.length > 0 ? tallyRoles(verdict.sources) : null;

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
        {verdict.context_gap && (
          <p className="ct-context-note">{verdict.context_gap}</p>
        )}
        {verdict.verdict !== "UNVERIFIABLE" && (
          <div
            className="ct-conf-row"
            role="meter"
            aria-valuenow={pct}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label={`Confidence ${pct}%`}
          >
            <div className="ct-conf-track">
              <div className="ct-conf-fill" style={{ width: `${pct}%` }} />
            </div>
            <span className="ct-conf-pct">{pct}%</span>
          </div>
        )}
      </div>
      <div className="ct-detail-block">
        {verdict.sources.length > 0 && (
          <div className="ct-detail-kv">
            <span className="ct-dk">Sources</span>
            <span className="ct-dv">
              {verdict.sources.length} checked
              {avgCred !== null ? ` · avg ${avgCred.toFixed(1)}` : ""}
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
