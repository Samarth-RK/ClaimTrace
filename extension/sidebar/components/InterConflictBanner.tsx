// §FR-29 — Result-level inter-claim conflict notice.
// V2-2 (transparency): instead of a bare "sources contradict each other", spell out
// WHICH sources and WHY, in plain language, so the warning is actionable rather than
// mysterious. Each conflict shows the backend's description + the two outlets involved.

import type { ConflictPair } from "../types";

/** Bare hostname for display (drops scheme, path and a leading www.). */
function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

export function InterConflictBanner({ conflicts }: { conflicts: ConflictPair[] }) {
  if (conflicts.length === 0) return null;
  return (
    <div className="ct-conflict-banner" role="note">
      <div className="ct-conflict-title">
        {conflicts.length === 1
          ? "Heads up: sources across two of these claims disagree"
          : `Heads up: sources across these claims disagree (${conflicts.length})`}
      </div>
      <ul className="ct-conflict-list">
        {conflicts.map((c, i) => (
          <li key={`${c.source_a_url}-${c.source_b_url}-${i}`} className="ct-conflict-item">
            <span className="ct-conflict-desc">{c.conflict_description}</span>
            <span className="ct-conflict-srcs">
              {hostOf(c.source_a_url)} vs {hostOf(c.source_b_url)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
