// §FR-31, FR-32, AC-17, AC-23 — Clickable sources, grouped by stance.
// Phase A (intuitive): each source leads with its overall 0–10 score (with the
// scale stated up front), then a plain-English Trust / Relevance / Recency
// breakdown so the number is never unexplained.

import type { RankedSource } from "../types";
import { credibilityTier, recencyCaveat } from "../lib/sourceDisplay";

const ROLE_GROUPS: { role: RankedSource["role"]; label: string }[] = [
  { role: "SUPPORTING", label: "Supporting" },
  { role: "CONTRADICTING", label: "Opposing" },
  { role: "NEUTRAL", label: "Neutral" },
];

function Metric({ label, score, hint }: { label: string; score: number; hint: string }) {
  return (
    <span className="ct-src-metric" title={hint}>
      <span className="ct-src-metric-label">{label}</span>
      <span className="ct-src-metric-val">{score.toFixed(1)}</span>
    </span>
  );
}

function SourceItem({ s, i }: { s: RankedSource; i: number }) {
  const tier = credibilityTier(s.credibility_score);
  const caveat = recencyCaveat(s);
  return (
    <li key={`${s.url}-${i}`} className="ct-source">
      <span
        className="ct-source-cred"
        title="Overall source score (0–10): trust, relevance and recency combined"
        aria-label={`Overall source score ${s.composite_score.toFixed(1)} out of 10, ${tier} trust`}
      >
        {s.composite_score.toFixed(1)}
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
            {tier} trust
          </span>
          {s.domain_unknown && (
            <>
              <span aria-hidden="true">·</span>
              <span className="ct-unknown" title="This site isn't in our list of known-credible outlets">
                unverified source
              </span>
            </>
          )}
          {caveat && (
            <>
              <span aria-hidden="true">·</span>
              <span className="ct-rec" title="How recent this source is, given the claim type">
                {caveat}
              </span>
            </>
          )}
        </div>
        <div className="ct-source-breakdown" aria-hidden="true">
          <Metric label="Trust" score={s.credibility_score} hint="How trustworthy the outlet is (0–10)" />
          <Metric label="Relevance" score={s.relevance_score} hint="How directly it addresses the claim (0–10)" />
          <Metric label="Recency" score={s.recency_score} hint="How up to date it is (0–10)" />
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
      <p className="ct-sources-help">
        Each source is scored 0–10 on trust, relevance and recency. The big number is the overall score.
      </p>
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
