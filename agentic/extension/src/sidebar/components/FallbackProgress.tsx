// DESIGN §17.2 fallback — staged fake-progress indicator (v1 LoadingState) shown when the
// live stream is unavailable and the sidebar is waiting on POST /api/verify.
import { useEffect, useState } from "react";

const STAGES = [
  "Extracting claims",
  "Researching evidence",
  "Reading and assessing sources",
  "Auditing conflicts and context",
  "Judging verdicts",
] as const;

const DWELL_MS = [4000, 12000, 10000, 8000];

export function FallbackProgress() {
  const [active, setActive] = useState(0);
  useEffect(() => {
    const timers: ReturnType<typeof setTimeout>[] = [];
    let acc = 0;
    DWELL_MS.forEach((d, i) => {
      acc += d;
      timers.push(setTimeout(() => setActive(i + 1), acc));
    });
    return () => timers.forEach(clearTimeout);
  }, []);
  return (
    <div className="ct-fallback" role="status" aria-live="polite" aria-label="Verifying claims">
      <p className="ct-dim ct-small">Live agent trace unavailable; waiting for the full result.</p>
      <ol className="ct-fallback-stages">
        {STAGES.map((label, i) => {
          const st = i < active ? "done" : i === active ? "active" : "pending";
          return (
            <li key={label} data-state={st} aria-current={st === "active" ? "step" : undefined}>
              <span className="ct-fallback-dot" aria-hidden="true">
                {st === "done" ? "✓" : ""}
              </span>
              {label}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
