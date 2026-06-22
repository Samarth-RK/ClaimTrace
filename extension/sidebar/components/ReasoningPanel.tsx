// §FR-31, AC-16, AC-23 — "View analysis" disclosure. Phase A: leads with a
// plain-English "How we checked this" narrative + the sources, and tucks the raw
// pipeline trace under a secondary "Technical details" toggle for auditors — so a
// normal reader gets sentences, not a metrics dump.

import { useId, useState } from "react";
import type { ClaimVerdict, ReasoningChain } from "../types";
import { SourceList } from "./SourceList";
import { analysisSteps } from "../lib/analysisNarrative";

type StringChainKey = Exclude<keyof ReasoningChain, "arbiter_note">;

const STEP_FIELDS: { key: StringChainKey; label: string }[] = [
  { key: "step_extraction", label: "Extraction" },
  { key: "step_retrieval",  label: "Retrieval" },
  { key: "step_ranking",    label: "Ranking" },
  { key: "step_context",    label: "Context" },
  { key: "step_conflict",   label: "Conflict" },
  { key: "step_metrics",    label: "Metrics" },
  { key: "step_verdict",    label: "Verdict" },
];

function TechnicalDetails({ chain }: { chain: ReasoningChain }) {
  const [open, setOpen] = useState(false);
  const regionId = useId();
  return (
    <div className="ct-tech">
      <button
        className="ct-tech-btn"
        aria-expanded={open}
        aria-controls={regionId}
        onClick={() => setOpen((o) => !o)}
      >
        <span>Technical details</span>
        <span className="ct-chevron" aria-hidden="true">›</span>
      </button>
      {open && (
        <div className="ct-tech-body" id={regionId} role="region" aria-label="Raw pipeline trace">
          {STEP_FIELDS.map(({ key, label }) => (
            <div className="ct-step" key={key}>
              <div className="ct-step-label">{label}</div>
              <div className="ct-step-body">{chain[key]}</div>
            </div>
          ))}
          {chain.arbiter_note && (
            <div className="ct-step ct-arbiter">
              <div className="ct-step-label">Arbiter</div>
              <div className="ct-step-body">{chain.arbiter_note}</div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function ReasoningPanel({ verdict }: { verdict: ClaimVerdict }) {
  const [open, setOpen] = useState(false);
  const regionId = useId();
  const steps = analysisSteps(verdict);

  return (
    <div className="ct-disclosure">
      <button
        className="ct-disclosure-btn"
        aria-expanded={open}
        aria-controls={regionId}
        onClick={() => setOpen((o) => !o)}
      >
        <span>View analysis</span>
        <span className="ct-chevron" aria-hidden="true">›</span>
      </button>
      {open && (
        <div
          className="ct-reasoning"
          id={regionId}
          role="region"
          aria-label="How we checked this claim"
        >
          <div className="ct-narrative">
            <div className="ct-narrative-title">How we checked this</div>
            {steps.map((step) => (
              <div className="ct-narr-step" key={step.label}>
                <div className="ct-narr-label">{step.label}</div>
                <div className="ct-narr-body">{step.body}</div>
              </div>
            ))}
          </div>
          <SourceList sources={verdict.sources} />
          <TechnicalDetails chain={verdict.reasoning_chain} />
        </div>
      )}
    </div>
  );
}
