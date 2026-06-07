// §FR-31, FR-32, AC-17, AC-23 — Clickable sources with credibility score and role

import type { RankedSource } from "../types";

export function SourceList({ sources }: { sources: RankedSource[] }) {
  if (sources.length === 0) {
    return <p className="ct-step-body">No qualifying sources.</p>;
  }
  return (
    <div className="ct-sources">
      <div className="ct-sources-title">Sources ({sources.length})</div>
      <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: "8px" }}>
        {sources.map((s, i) => (
          <li key={`${s.url}-${i}`} className="ct-source">
            <span
              className="ct-source-cred"
              aria-label={`Credibility ${s.credibility_score.toFixed(1)} out of 10`}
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
                <span className="ct-role" data-role={s.role}>
                  {s.role.toLowerCase()}
                </span>
              </div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
