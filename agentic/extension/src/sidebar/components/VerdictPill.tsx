// DESIGN §17.3 — verdict colours always carry a text label.
import type { Verdict } from "../types";
import { VERDICT_LABEL } from "../resultState";

export function VerdictPill({ verdict, error = false, small = false }: { verdict: Verdict; error?: boolean; small?: boolean }) {
  return (
    <span
      className={`ct-pill${small ? " ct-pill-sm" : ""}`}
      data-verdict={error ? "ERROR" : verdict}
    >
      <span className="ct-pill-dot" aria-hidden="true" />
      {error ? "Error" : VERDICT_LABEL[verdict]}
    </span>
  );
}
