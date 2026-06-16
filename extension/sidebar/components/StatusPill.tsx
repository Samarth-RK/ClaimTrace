// §FR-33, AC-15 — Status pill mapping all 5 verdicts + error state

import type { Verdict } from "../types";

const PILL: Record<Verdict, { label: string; cls: string }> = {
  VERIFIED:           { label: "Verified",     cls: "ct-pill-verified" },
  FALSE:              { label: "False",         cls: "ct-pill-false" },
  DISPUTED:           { label: "Disputed",      cls: "ct-pill-disputed" },
  MISLEADING_CONTEXT: { label: "Misleading",    cls: "ct-pill-misleading" },
  UNVERIFIABLE:       { label: "Unverifiable",  cls: "ct-pill-unverifiable" },
};

export function StatusPill({
  verdict,
  errorFlag,
}: {
  verdict: Verdict;
  errorFlag: string | null;
}) {
  if (errorFlag) {
    return (
      <span className="ct-status-pill ct-pill-error" role="status">
        <span className="ct-status-dot" aria-hidden="true" />
        Error
      </span>
    );
  }
  const { label, cls } = PILL[verdict];
  return (
    <span className={`ct-status-pill ${cls}`} role="status" data-verdict={verdict}>
      <span className="ct-status-dot" aria-hidden="true" />
      {label}
    </span>
  );
}
