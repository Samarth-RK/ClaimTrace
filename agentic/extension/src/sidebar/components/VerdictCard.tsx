// DESIGN §17.1 — claim card: v1 card + basis chip + "rule agrees/disagrees" badge + floor note,
// judge reasoning, missing context, conflicts, sources, searches, reasoning chain, degradations.
import { useState, type ReactNode } from "react";
import type { ClaimVerdict } from "../types";
import { VerdictPill } from "./VerdictPill";
import { SourceList } from "./SourceList";
import { ContextGap } from "./ContextGap";
import { ConflictNote } from "./ConflictNote";
import { BASIS_LABEL, CHECKABILITY_LABEL, PURPOSE_LABEL, humanize } from "./labels";
import { ERROR_FLAG_TEXT, VERDICT_LABEL, VERDICT_MEANING, pct } from "../resultState";

const CHAIN_STEPS: { key: keyof ClaimVerdict["reasoning_chain"]; label: string }[] = [
  { key: "step_extraction", label: "Extraction" },
  { key: "step_retrieval", label: "Retrieval" },
  { key: "step_ranking", label: "Ranking" },
  { key: "step_context", label: "Context" },
  { key: "step_conflict", label: "Conflict" },
  { key: "step_metrics", label: "Metrics" },
  { key: "step_verdict", label: "Verdict" },
];

function Disclosure({ label, children }: { label: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="ct-disclosure">
      <button type="button" className="ct-disclosure-btn" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <span>{label}</span>
        <span className="ct-chevron" aria-hidden="true">
          ›
        </span>
      </button>
      {open && <div className="ct-disclosure-body">{children}</div>}
    </div>
  );
}

function ConfidenceBar({ verdict }: { verdict: ClaimVerdict }) {
  const value = Math.round(verdict.confidence * 100);
  const tone = value >= 65 ? "high" : value >= 40 ? "mid" : "low";
  const sourceText =
    verdict.confidence_source === "calibrated_llm"
      ? "judge confidence, calibrated"
      : verdict.confidence_source === "deterministic"
        ? "computed from source metrics"
        : "no confidence available";
  return (
    <div className="ct-confidence">
      <div className="ct-confidence-top">
        <span>Confidence</span>
        <span className="ct-confidence-val" data-tone={tone}>
          {value}%
        </span>
      </div>
      <div
        className="ct-confidence-track"
        role="meter"
        aria-label={`Confidence ${value} percent`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={value}
      >
        <div className="ct-confidence-fill" data-tone={tone} style={{ width: `${value}%` }} />
      </div>
      <div className="ct-dim ct-small">{sourceText}</div>
    </div>
  );
}

export function RuleBadge({ verdict }: { verdict: ClaimVerdict }) {
  if (verdict.rule_agrees === null || verdict.advisory_verdict === null) return null;
  return verdict.rule_agrees ? (
    <span className="ct-chip" data-tone="good" title={verdict.verdict_rule}>
      Rule agrees
    </span>
  ) : (
    <span className="ct-chip" data-tone="warn" title={verdict.verdict_rule}>
      Rule disagrees: {VERDICT_LABEL[verdict.advisory_verdict]}
    </span>
  );
}

// DESIGN §17.1 — per-claim error card (error_flag set).
function ErrorCard({ verdict, index }: { verdict: ClaimVerdict; index: number }) {
  const flag = verdict.error_flag;
  return (
    <article className="ct-card" data-error="true" aria-label={`Claim ${index}: could not be checked`}>
      <div className="ct-card-body">
        <div className="ct-card-top">
          <VerdictPill verdict={verdict.verdict} error />
          <span className="ct-claim-num">Claim {index}</span>
        </div>
        <p className="ct-claim-text">{verdict.claim_text}</p>
        <p className="ct-error-msg">{flag ? ERROR_FLAG_TEXT[flag] : "This claim could not be checked."}</p>
      </div>
    </article>
  );
}

export function VerdictCard({ verdict, index }: { verdict: ClaimVerdict; index: number }) {
  if (verdict.error_flag) return <ErrorCard verdict={verdict} index={index} />;
  const reasoning = verdict.judge_reasoning ?? verdict.reasoning_chain.step_verdict;
  const degradations = [...verdict.degradations, ...verdict.consistency_warnings];
  return (
    <article
      className="ct-card"
      data-verdict={verdict.verdict}
      aria-label={`Claim ${index}: ${VERDICT_LABEL[verdict.verdict]}`}
    >
      <div className="ct-card-body">
        <div className="ct-card-top">
          <VerdictPill verdict={verdict.verdict} />
          <span className="ct-claim-num">Claim {index}</span>
        </div>
        <p className="ct-claim-text">{verdict.claim_text}</p>
        <p className="ct-meaning">{VERDICT_MEANING[verdict.verdict]}</p>
        <div className="ct-chips">
          <span className="ct-chip" data-kind="basis">
            {BASIS_LABEL[verdict.verdict_basis]}
          </span>
          {verdict.checkability !== "checkable" && (
            <span className="ct-chip">{CHECKABILITY_LABEL[verdict.checkability]}</span>
          )}
          <RuleBadge verdict={verdict} />
          {verdict.research_rounds > 1 && <span className="ct-chip">2 research rounds</span>}
        </div>
        {verdict.floor_applied && (
          <p className="ct-floor-note" role="note">
            Safety floor applied: the judge leaned towards Verified, but there were too few credible sources to
            confirm it, so the verdict was lowered to Unverifiable.
          </p>
        )}
        {verdict.confidence_source !== "none" && <ConfidenceBar verdict={verdict} />}
        {reasoning && <p className="ct-reasoning">{reasoning}</p>}
      </div>

      <div className="ct-card-sections">
        <ContextGap verdict={verdict} />
        <ConflictNote intra={verdict.intra_conflict} arbiterNote={verdict.reasoning_chain.arbiter_note} />
        <SourceList sources={verdict.sources} />
        {degradations.length > 0 && (
          <div className="ct-degradations" aria-label="Quality notes">
            {degradations.map((d) => (
              <span key={d} className="ct-chip" data-tone="warn">
                {humanize(d)}
              </span>
            ))}
          </div>
        )}
      </div>

      {verdict.queries.length > 0 && (
        <Disclosure label={`Searches run (${verdict.queries.length})`}>
          <ul className="ct-queries">
            {verdict.queries.map((q, i) => (
              <li key={`${q.query}-${i}`}>
                <span className="ct-purpose" data-purpose={q.purpose}>
                  {PURPOSE_LABEL[q.purpose]}
                </span>
                <span className="ct-query-text">{q.query}</span>
                <span className="ct-dim ct-small">
                  {q.error ? "failed" : `${q.result_count} results`}
                  {q.round > 1 ? " · round 2" : ""}
                </span>
              </li>
            ))}
          </ul>
        </Disclosure>
      )}
      <Disclosure label="How this verdict was reached">
        <dl className="ct-chain">
          {CHAIN_STEPS.map(({ key, label }) => {
            const text = verdict.reasoning_chain[key];
            return text ? (
              <div key={key}>
                <dt>{label}</dt>
                <dd>{text}</dd>
              </div>
            ) : null;
          })}
          <div>
            <dt>Advisory rule</dt>
            <dd className="ct-mono">{verdict.verdict_rule}</dd>
          </div>
          {verdict.metrics && (
            <div>
              <dt>Metrics</dt>
              <dd className="ct-mono">
                support {pct(verdict.metrics.support_score)} · contradict {pct(verdict.metrics.contradiction_score)} ·
                avg score {verdict.metrics.avg_credibility.toFixed(1)}/10 · sources {verdict.metrics.source_count}
              </dd>
            </div>
          )}
        </dl>
      </Disclosure>
    </article>
  );
}
