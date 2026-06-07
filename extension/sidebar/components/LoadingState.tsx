// §FR-7, AC-23 — 5-stage progress indicator with estimated timeline

import { useEffect, useState } from "react";

const STAGES = [
  "Extracting claims",
  "Retrieving evidence",
  "Ranking sources",
  "Analysing context & conflicts",
  "Synthesising verdicts",
] as const;

// Per-stage dwell times (ms), summing to ~6 s; last stage holds until response arrives.
// Aligned to §13.1 latency budget.
const DWELL = [1200, 1600, 1400, 1400];

export function LoadingState() {
  const [active, setActive] = useState(0);

  useEffect(() => {
    const timers: ReturnType<typeof setTimeout>[] = [];
    let acc = 0;
    DWELL.forEach((d, i) => {
      acc += d;
      timers.push(setTimeout(() => setActive(i + 1), acc));
    });
    return () => timers.forEach(clearTimeout);
  }, []);

  return (
    <div className="ct-loading" role="status" aria-live="polite" aria-label="Verifying claims">
      {STAGES.map((label, i) => {
        const state = i < active ? "done" : i === active ? "active" : "pending";
        return (
          <div className="ct-stage" data-state={state} key={label} aria-current={state === "active" ? true : undefined}>
            <span className="ct-stage-dot" aria-hidden="true">
              {state === "done" ? "✓" : ""}
            </span>
            <span>{label}</span>
          </div>
        );
      })}
    </div>
  );
}
