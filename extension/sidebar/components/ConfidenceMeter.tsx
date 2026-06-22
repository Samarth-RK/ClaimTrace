// §FR-30, AC-23 — Confidence, explained. Instead of one opaque %, we show the
// headline confidence AND the two things that drive it: how good the sources are
// (Source quality) and how much they agree (Agreement). Mirrors the backend
// formula confidence = source_quality × agreement (see lib/analysisNarrative).

import type { ClaimVerdict } from "../types";
import { confidenceDrivers } from "../lib/analysisNarrative";

function Bar({ pct, tone }: { pct: number; tone: string }) {
  return (
    <div className="ct-cm-track">
      <div className={`ct-cm-fill ${tone}`} style={{ width: `${pct}%` }} />
    </div>
  );
}

export function ConfidenceMeter({ verdict }: { verdict: ClaimVerdict }) {
  const d = confidenceDrivers(verdict);
  const overallPct = Math.round(d.overall * 100);
  const qualityPct = Math.round(d.quality * 100);
  const agreePct = Math.round(d.agreement.factor * 100);

  const overallTone =
    overallPct >= 65 ? "ct-tone-high" : overallPct >= 40 ? "ct-tone-mid" : "ct-tone-low";
  const agreeTone =
    d.agreement.label === "Strong" ? "ct-tone-high" :
    d.agreement.label === "Mixed" ? "ct-tone-mid" : "ct-tone-low";

  return (
    <div className="ct-cm">
      <div
        className="ct-cm-headline"
        role="meter"
        aria-valuenow={overallPct}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={`Confidence ${overallPct} percent`}
      >
        <span className="ct-cm-h-label">How confident we are</span>
        <span className={`ct-cm-h-pct ${overallTone}`}>{overallPct}%</span>
      </div>
      <p className="ct-cm-note">This combines two things:</p>

      <div className="ct-cm-driver">
        <div className="ct-cm-d-top">
          <span title="How trustworthy, on-topic and recent the sources are (0–100%)">
            Source quality
          </span>
          <span className="ct-cm-d-val">{qualityPct}%</span>
        </div>
        <Bar pct={qualityPct} tone="ct-tone-neutral" />
      </div>

      <div className="ct-cm-driver">
        <div className="ct-cm-d-top">
          <span title="Whether credible sources agree with each other">Agreement</span>
          <span className="ct-cm-d-val">{d.agreement.label}</span>
        </div>
        <Bar pct={agreePct} tone={agreeTone} />
      </div>
    </div>
  );
}
