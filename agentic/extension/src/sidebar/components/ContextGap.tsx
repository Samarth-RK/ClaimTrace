// DESIGN Â§9, Â§17.1 â€” graded context-gap view: severity bar, archetype, grounded label, and
// for MISLEADING_CONTEXT the literal-vs-implied contrast. Since amendment wp7.5 the verdict
// carries `literal_core` and `implied_conclusion`, which are quoted directly; the core-stance
// metrics add how the sources treat the literal statement.
import type { ClaimVerdict } from "../types";
import { ARCHETYPE_LABEL } from "./labels";
import { pct } from "../resultState";

export function severityBand(severity: number): "low" | "medium" | "high" {
  return severity >= 0.7 ? "high" : severity >= 0.3 ? "medium" : "low";
}

// DESIGN §9.1 — the literal core's standing, from the core-stance metrics.
export function literalCoreText(verdict: ClaimVerdict): string {
  const m = verdict.metrics;
  if (!m) return "The literal statement was checked against the sources below.";
  if (m.core_support_score > m.core_contradiction_score)
    return `The literal statement holds: ${pct(m.core_support_score)} of top sources support its core fact.`;
  if (m.core_contradiction_score > m.core_support_score)
    return `Even the literal statement is contested: ${pct(m.core_contradiction_score)} of top sources contradict its core fact.`;
  return "The sources neither clearly confirm nor deny the literal statement.";
}

export function ContextGap({ verdict }: { verdict: ClaimVerdict }) {
  const ctx = verdict.context;
  const statement = verdict.missing_context ?? verdict.context_gap ?? ctx?.missing_context ?? null;
  const misleading = verdict.verdict === "MISLEADING_CONTEXT";
  if (!statement && !(ctx && ctx.present)) return null;

  const severity = ctx?.severity ?? 0;
  const band = severityBand(severity);
  const literalStanding = literalCoreText(verdict);
  const implied = verdict.implied_conclusion;

  return (
    <section className="ct-context" data-severity={band} aria-label="Missing context">
      <div className="ct-section-title">Missing context</div>
      {misleading && (
        <dl className="ct-literal-implied">
          <div>
            <dt>Literally stated</dt>
            <dd>
              {verdict.literal_core && <q className="ct-li-quote">{verdict.literal_core}</q>}
              <span className="ct-literal-standing">{literalStanding}</span>
            </dd>
          </div>
          <div>
            <dt>What it implies</dt>
            <dd>
              {implied ? (
                <q className="ct-li-quote">{implied}</q>
              ) : (
                (statement ?? "The framing suggests more than the evidence shows.")
              )}
            </dd>
          </div>
        </dl>
      )}
      {(misleading ? Boolean(implied) && statement : statement) && (
        <p className="ct-context-text">{statement}</p>
      )}
      {ctx && ctx.present && (
        <div className="ct-context-meta">
          {ctx.archetype && <span className="ct-chip">{ARCHETYPE_LABEL[ctx.archetype]}</span>}
          <span
            className="ct-chip"
            data-grounded={ctx.grounded ? "yes" : "no"}
            title={
              ctx.grounded
                ? `Backed by ${ctx.grounding_source_ids.join(", ") || "the selected sources"}`
                : "Not backed by a cited source"
            }
          >
            {ctx.grounded ? "Grounded in sources" : "Ungrounded"}
          </span>
          <span className="ct-severity" title="How much the missing context changes the meaning">
            <span className="ct-severity-label">Severity {band}</span>
            <span
              className="ct-severity-track"
              role="meter"
              aria-label={`Context severity ${pct(severity)}`}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(severity * 100)}
            >
              <span className="ct-severity-fill" style={{ width: pct(severity) }} />
            </span>
          </span>
        </div>
      )}
    </section>
  );
}
