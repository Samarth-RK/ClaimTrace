// §FR-33, AC-15, AC-23 — 5-colour verdict pill with accessible label

import type { Verdict } from "../types";
import { VERDICT_LABEL } from "../lib/verdictSummary";

export function VerdictBadge({ verdict }: { verdict: Verdict }) {
  return (
    <span
      className="ct-badge"
      data-verdict={verdict}
      role="status"
      aria-label={`Verdict: ${VERDICT_LABEL[verdict]}`}
    >
      {VERDICT_LABEL[verdict]}
    </span>
  );
}
