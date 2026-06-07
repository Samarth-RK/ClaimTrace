// §FR-30, AC-23 — Confidence bar with ARIA meter role

export function ConfidenceMeter({ confidence }: { confidence: number }) {
  const pct = Math.round(Math.max(0, Math.min(1, confidence)) * 100);
  return (
    <div className="ct-confidence">
      <div
        className="ct-confidence-track"
        role="meter"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={`Confidence ${pct} percent`}
      >
        <div className="ct-confidence-fill" style={{ width: `${pct}%` }} />
      </div>
      <span className="ct-confidence-label">{pct}%</span>
    </div>
  );
}
