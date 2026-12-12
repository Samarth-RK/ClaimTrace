// DESIGN §7.1, §17.1 — display labels for enum values (shared by components).
import type {
  AgentName,
  Checkability,
  ConflictKind,
  ConflictLeaning,
  ContextArchetype,
  SearchPurpose,
  Stage,
  Stance,
  VerdictBasis,
} from "../types";

export const BASIS_LABEL: Record<VerdictBasis, string> = {
  not_checkable: "Not checkable",
  insufficient_evidence: "Insufficient evidence",
  evidence_supports: "Evidence supports",
  evidence_refutes: "Evidence refutes",
  evidence_split: "Evidence split",
  true_but_incomplete: "True but incomplete",
  system_error: "System error",
};

export const CHECKABILITY_LABEL: Record<Checkability, string> = {
  checkable: "Checkable",
  future_prediction: "Future prediction",
  unfalsifiable: "Unfalsifiable",
  private_or_unknowable: "Private or unknowable",
};

export const STANCE_LABEL: Record<Stance, string> = {
  SUPPORTING: "Supports",
  CONTRADICTING: "Contradicts",
  NEUTRAL: "Neutral",
};

export const ARCHETYPE_LABEL: Record<ContextArchetype, string> = {
  missing_denominator: "Missing denominator",
  base_rate_fallacy: "Base-rate fallacy",
  correlation_as_causation: "Correlation presented as causation",
  cherry_picked_timeframe: "Cherry-picked timeframe",
  missing_comparison_baseline: "Missing comparison baseline",
  missing_methodology: "Missing methodology",
  absolute_overstatement: "Absolute overstatement",
  unsupported_implication: "Unsupported implication",
};

export const CONFLICT_KIND_LABEL: Record<ConflictKind, string> = {
  factual: "Factual",
  methodological: "Methodological",
  temporal: "Temporal",
  scope: "Scope",
};

export const LEANING_LABEL: Record<ConflictLeaning, string> = {
  supports: "Leans toward supporting",
  refutes: "Leans toward refuting",
  genuinely_split: "Genuinely split",
  unclear: "Unclear",
};

export const AGENT_LABEL: Record<AgentName, string> = {
  claim_extractor: "Claim extractor",
  researcher: "Researcher",
  evidence_analyst: "Evidence analyst",
  conflict_auditor: "Conflict auditor",
  cross_claim_auditor: "Cross-claim auditor",
  verdict_judge: "Verdict judge",
};

export const STAGE_LABEL: Record<Stage, string> = {
  intake: "Intake",
  extraction: "Extraction",
  research: "Research",
  fetch: "Fetch",
  analysis: "Analysis",
  conflict_audit: "Conflict audit",
  cross_claim_audit: "Cross-claim audit",
  judgement: "Judgement",
  re_research: "Re-research",
  assembly: "Assembly",
};

export const PURPOSE_LABEL: Record<SearchPurpose, string> = {
  direct: "direct",
  official: "official",
  counter: "counter",
  context: "context",
  followup: "follow-up",
  adjudication: "adjudication",
};

/** "https://www.example.com/x" → "example.com". */
export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** snake_case flag → "Snake case flag". */
export function humanize(flag: string): string {
  const s = flag.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}
