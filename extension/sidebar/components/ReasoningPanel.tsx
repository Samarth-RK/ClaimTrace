// §FR-31, AC-16, AC-23 — Collapsible disclosure showing all ReasoningChain fields + sources

import { useId, useState } from "react";
import type { ClaimVerdict, ReasoningChain } from "../types";
import { SourceList } from "./SourceList";

type StringChainKey = Exclude<keyof ReasoningChain, "arbiter_note">;

const STEP_FIELDS: { key: StringChainKey; label: string }[] = [
  { key: "step_extraction", label: "Extraction" },
  { key: "step_retrieval", label: "Retrieval" },
  { key: "step_ranking", label: "Ranking" },
  { key: "step_context", label: "Context" },
  { key: "step_conflict", label: "Conflict" },
  { key: "step_metrics", label: "Metrics" },
  { key: "step_verdict", label: "Verdict" },
];

export function ReasoningPanel({ verdict }: { verdict: ClaimVerdict }) {
  const [open, setOpen] = useState(false);
  const regionId = useId();
  const chain = verdict.reasoning_chain;

  return (
    <div className="ct-disclosure">
      <button
        className="ct-disclosure-btn"
        aria-expanded={open}
        aria-controls={regionId}
        onClick={() => setOpen((o) => !o)}
      >
        <span>How we decided</span>
        <span className="ct-chevron" aria-hidden="true">›</span>
      </button>
      {open && (
        <div className="ct-reasoning" id={regionId} role="region" aria-label="Reasoning chain">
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
          <SourceList sources={verdict.sources} />
        </div>
      )}
    </div>
  );
}
