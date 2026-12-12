// DESIGN §8.4, §8.5, §17.1 — intra-claim conflict (pairs, kind, leaning, arbiter note) and
// the result-level cross-claim conflicts banner.
import type { ConflictPair, IntraConflictResult } from "../types";
import { CONFLICT_KIND_LABEL, LEANING_LABEL, hostOf } from "./labels";
import { pct } from "../resultState";

export function ConflictNote({
  intra,
  arbiterNote,
}: {
  intra: IntraConflictResult | null;
  arbiterNote: string | null;
}) {
  const note = intra?.adjudication_note ?? arbiterNote ?? null;
  const hasConflict = intra !== null && intra.intra_conflict;
  if (!hasConflict && !note) return null;
  return (
    <section className="ct-conflict" aria-label="Conflicting sources">
      <div className="ct-section-title">Sources disagree</div>
      {intra && hasConflict && (
        <div className="ct-conflict-meta">
          {intra.kind && <span className="ct-chip">{CONFLICT_KIND_LABEL[intra.kind]} conflict</span>}
          <span className="ct-chip">Severity {pct(intra.severity)}</span>
          {intra.leaning && <span className="ct-chip">{LEANING_LABEL[intra.leaning]}</span>}
        </div>
      )}
      {intra && intra.conflict_pairs.length > 0 && (
        <ul className="ct-conflict-pairs">
          {intra.conflict_pairs.map((p) => (
            <li key={`${p.source_a_id}-${p.source_b_id}`}>
              <span className="ct-conflict-ids">
                {p.source_a_id} ({hostOf(p.source_a_url)}) vs {p.source_b_id} ({hostOf(p.source_b_url)})
              </span>
              <span className="ct-conflict-desc">{p.conflict_description}</span>
            </li>
          ))}
        </ul>
      )}
      {note && (
        <p className="ct-arbiter">
          <span className="ct-arbiter-label">Arbiter note: </span>
          {note}
        </p>
      )}
    </section>
  );
}

export function CrossClaimConflicts({
  conflicts,
  claimLabel,
}: {
  conflicts: readonly ConflictPair[];
  claimLabel: (claimId: string) => string;
}) {
  if (conflicts.length === 0) return null;
  return (
    <section className="ct-cross" role="note" aria-label="Conflicts between claims">
      <div className="ct-section-title">
        {conflicts.length === 1
          ? "Sources across two claims disagree"
          : `Sources across these claims disagree (${conflicts.length})`}
      </div>
      <ul className="ct-conflict-pairs">
        {conflicts.map((c, i) => (
          <li key={`${c.claim_a_id}-${c.claim_b_id}-${i}`}>
            <span className="ct-conflict-ids">
              {claimLabel(c.claim_a_id)} ({hostOf(c.source_a_url)}) vs {claimLabel(c.claim_b_id)} (
              {hostOf(c.source_b_url)}) · severity {pct(c.severity)}
            </span>
            <span className="ct-conflict-desc">{c.conflict_description}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
