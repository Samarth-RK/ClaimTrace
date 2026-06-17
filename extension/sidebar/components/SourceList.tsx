// §FR-31, FR-32, AC-17, AC-23 — Clickable sources with credibility score and role.
// Step 1 (transparency): sources are grouped by stance (supporting / opposing / neutral)
// and each shows its credibility tier, an unknown-domain flag, and a recency caveat.

import type { RankedSource } from "../types";
import { credibilityTier, recencyCaveat } from "../lib/sourceDisplay";

const ROLE_GROUPS: { role: RankedSource["role"]; label: string }[] = [
  { role: "SUPPORTING", label: "Supporting" },
  { role: "CONTRADICTING", label: "Opposing" },
  { role: "NEUTRAL", label: "Neutral" },
];

function SourceItem({ s, i }: { s: RankedSource; i: number }) {
  const tier = credibilityTier(s.credibility_score);
  const caveat = recencyCaveat(s);
  return (
    <li key={`${s.url}-${i}`} className="ct-source">
      <span
        className="ct-source-cred"
        aria-label={`Credibility ${s.credibility_score.toFixed(1)} out of 10, ${tier} tier`}
      >
        {s.credibility_score.toFixed(1)}
      </span>
      <div className="ct-source-main">
        <a
          className="ct-source-link"
          href={s.url}
          target="_blank"
          rel="noopener noreferrer"
          title={s.title}
        >
          {s.title || s.domain}
        </a>
        <div className="ct-source-meta">
          <span>{s.domain}</span>
          <span aria-hidden="true">·</span>
          <span className="ct-tier" data-tier={tier}>
            {tier}
          </span>
          {s.domain_unknown && (
            <>
              <span aria-hidden="true">·</span>
              <span className="ct-unknown" title="Domain is not in the curated credibility list">
                unverified source
              </span>
            </>
          )}
          {caveat && (
            <>
              <span aria-hidden="true">·</span>
              <span className="ct-rec" title="Recency caveat (claim-type aware)">
                {caveat}
              </span>
            </>
          )}
        </div>
      </div>
    </li>
  );
}

export function SourceList({ sources }: { sources: RankedSource[] }) {
  if (sources.length === 0) {
    return <p className="ct-step-body">No qualifying sources.</p>;
  }
  return (
    <div className="ct-sources">
      <div className="ct-sources-title">Sources ({sources.length})</div>
      {ROLE_GROUPS.map(({ role, label }) => {
        const group = sources.filter((s) => s.role === role);
        if (group.length === 0) return null;
        return (
          <div className="ct-source-group" key={role}>
            <div className="ct-source-group-label" data-role={role}>
              {label} ({group.length})
            </div>
            <ul className="ct-source-ul">
              {group.map((s, i) => (
                <SourceItem key={`${s.url}-${i}`} s={s} i={i} />
              ))}
            </ul>
          </div>
        );
      })}
    </div>
  );
}
