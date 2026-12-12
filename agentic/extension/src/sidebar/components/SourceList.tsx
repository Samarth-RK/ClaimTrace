// DESIGN §7.4 ScoredSource, §17.1 — sources grouped by stance (as stated), with credibility
// tier, core stance when it differs, and the verbatim evidence quote.
import { useState } from "react";
import type { ScoredSource, Stance } from "../types";
import { STANCE_LABEL, humanize } from "./labels";

const GROUPS: { role: Stance; label: string }[] = [
  { role: "SUPPORTING", label: "Supporting" },
  { role: "CONTRADICTING", label: "Contradicting" },
  { role: "NEUTRAL", label: "Neutral" },
];

function credibilityBand(score: number): "high" | "medium" | "low" {
  return score >= 7.5 ? "high" : score >= 5 ? "medium" : "low";
}

function year(iso: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d.toISOString().slice(0, 10);
}

function SourceItem({ s }: { s: ScoredSource }) {
  const [open, setOpen] = useState(false);
  const band = credibilityBand(s.credibility_score);
  const date = year(s.published_at);
  const coreDiffers = s.core_stance !== s.role;
  return (
    <li className="ct-source" data-role={s.role}>
      <div className="ct-source-head">
        <span
          className="ct-source-score"
          title="Overall source score (0-10): credibility, relevance and recency combined"
          aria-label={`Overall score ${s.composite_score.toFixed(1)} out of 10`}
        >
          {s.composite_score.toFixed(1)}
        </span>
        <div className="ct-source-main">
          <a className="ct-source-link" href={s.url} target="_blank" rel="noopener noreferrer" title={s.title}>
            <span className="ct-source-id">{s.source_id}</span> {s.title || s.domain}
          </a>
          <div className="ct-source-meta">
            <span>{s.domain}</span>
            <span className="ct-cred" data-band={band} title={`Domain credibility ${s.credibility_score.toFixed(1)}/10`}>
              credibility {s.credibility_score.toFixed(1)} · {humanize(s.credibility_tier)}
            </span>
            {s.domain_unknown && <span className="ct-warn-text">unrecognised outlet</span>}
            {date && (
              <span title={s.recency_estimated ? "Publication date estimated" : "Publication date"}>
                {s.recency_estimated ? "~" : ""}
                {date}
              </span>
            )}
          </div>
        </div>
        <span className="ct-stance" data-role={s.role}>
          {STANCE_LABEL[s.role]}
        </span>
      </div>
      {s.evidence_quote && (
        <blockquote className="ct-quote" cite={s.url}>
          “{s.evidence_quote}”
        </blockquote>
      )}
      {coreDiffers && (
        <p className="ct-core-stance">
          Toward the literal core fact: <strong>{STANCE_LABEL[s.core_stance].toLowerCase()}</strong>
        </p>
      )}
      {(s.stance_rationale || s.summary) && (
        <>
          <button
            type="button"
            className="ct-link-btn"
            aria-expanded={open}
            onClick={() => setOpen((o) => !o)}
          >
            {open ? "Hide details" : "Why this stance"}
          </button>
          {open && (
            <div className="ct-source-detail">
              {s.stance_rationale && <p>{s.stance_rationale}</p>}
              <p className="ct-scores">
                Credibility {s.credibility_score.toFixed(1)} · Relevance {s.relevance_score.toFixed(1)} · Recency{" "}
                {s.recency_score.toFixed(1)}
              </p>
              {s.summary && <p className="ct-dim">{s.summary}</p>}
            </div>
          )}
        </>
      )}
    </li>
  );
}

export function SourceList({ sources }: { sources: readonly ScoredSource[] }) {
  if (sources.length === 0) return <p className="ct-dim">No qualifying sources were found.</p>;
  return (
    <section className="ct-sources" aria-label="Evidence sources">
      <div className="ct-section-title">Evidence ({sources.length})</div>
      {GROUPS.map(({ role, label }) => {
        const group = sources.filter((s) => s.role === role);
        if (group.length === 0) return null;
        return (
          <div className="ct-source-group" key={role}>
            <div className="ct-group-label" data-role={role}>
              {label} ({group.length})
            </div>
            <ul className="ct-source-ul">
              {group.map((s) => (
                <SourceItem key={s.source_id} s={s} />
              ))}
            </ul>
          </div>
        );
      })}
    </section>
  );
}
