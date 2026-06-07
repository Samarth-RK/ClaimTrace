// §FR-29 — Result-level inter-claim conflict notice

import type { ConflictPair } from "../types";

export function InterConflictBanner({ conflicts }: { conflicts: ConflictPair[] }) {
  if (conflicts.length === 0) return null;
  return (
    <div className="ct-conflict-banner" role="note">
      {conflicts.length === 1
        ? "Sources cited across two of these claims contradict each other."
        : `Sources cited across these claims contain ${conflicts.length} cross-claim contradictions.`}
    </div>
  );
}
