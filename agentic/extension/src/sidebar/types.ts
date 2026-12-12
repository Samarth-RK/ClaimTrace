// DESIGN §7.1–§7.5, §14 — TypeScript mirror of the Pydantic wire models.
//
// Hand-written to match `model_dump(mode="json")` output exactly: every field that has a
// Python default is still always present on the wire, so it is typed as required here.
// `X | None` in Python maps to `X | null`. Datetimes are ISO-8601 strings.
// tests/contract.test.ts validates the fixtures typed with these interfaces against
// tests/fixtures/schema/verification_result.schema.json (WP1's exported JSON schema).

// ---------------------------------------------------------------- §7.1 enums
export type Verdict = "VERIFIED" | "FALSE" | "DISPUTED" | "MISLEADING_CONTEXT" | "UNVERIFIABLE";

export const VERDICTS: readonly Verdict[] = [
  "VERIFIED",
  "FALSE",
  "DISPUTED",
  "MISLEADING_CONTEXT",
  "UNVERIFIABLE",
] as const;

export type VerdictBasis =
  | "not_checkable"
  | "insufficient_evidence"
  | "evidence_supports"
  | "evidence_refutes"
  | "evidence_split"
  | "true_but_incomplete"
  | "system_error";

export type ClaimType = "economic" | "scientific" | "historical" | "political" | "medical" | "other";

export type Stance = "SUPPORTING" | "CONTRADICTING" | "NEUTRAL";

export type Checkability =
  | "checkable"
  | "future_prediction"
  | "unfalsifiable"
  | "private_or_unknowable";

export type ModelTier = "fast" | "smart";

export type SearchPurpose = "direct" | "official" | "counter" | "context" | "followup" | "adjudication";

export type ContextArchetype =
  | "missing_denominator"
  | "base_rate_fallacy"
  | "correlation_as_causation"
  | "cherry_picked_timeframe"
  | "missing_comparison_baseline"
  | "missing_methodology"
  | "absolute_overstatement"
  | "unsupported_implication";

export type ConflictKind = "factual" | "methodological" | "temporal" | "scope";

export type ConflictLeaning = "supports" | "refutes" | "genuinely_split" | "unclear";

export type ErrorFlag =
  | "timeout"
  | "source_error"
  | "llm_unavailable"
  | "llm_parse_error"
  | "llm_validation_error"
  | "llm_refusal"
  | "budget_exhausted"
  | "internal_error";

export type Degradation =
  | "search_fallback_used"
  | "search_partial"
  | "fetch_partial"
  | "research_defaulted"
  | "analysis_defaulted"
  | "conflict_audit_defaulted"
  | "cross_claim_failed"
  | "re_research_skipped"
  | "snapshot_miss"
  | "judge_forced"
  | "consistency_warning";

export type RequestErrorCode =
  | "validation_error"
  | "language_not_supported"
  | "no_claims"
  | "forbidden_origin"
  | "rate_limit_exceeded"
  | "llm_unavailable"
  | "service_busy"
  | "not_ready"
  | "internal_error"
  | "not_found"
  | "unauthorized";

export type AgentName =
  | "claim_extractor"
  | "researcher"
  | "evidence_analyst"
  | "conflict_auditor"
  | "cross_claim_auditor"
  | "verdict_judge";

export type Stage =
  | "intake"
  | "extraction"
  | "research"
  | "fetch"
  | "analysis"
  | "conflict_audit"
  | "cross_claim_audit"
  | "judgement"
  | "re_research"
  | "assembly";

export type SearchBackendName = "serper" | "tavily" | "brave" | "snapshot";

export type StopReason = "end_turn" | "tool_use" | "max_tokens" | "refusal" | "other";

// ---------------------------------------------------------------- §7.2
export interface Usage {
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
}

// ---------------------------------------------------------------- §7.3 trace
export type TraceEventType =
  | "run_started"
  | "cache_hit"
  | "stage_started"
  | "stage_finished"
  | "claims_extracted"
  | "agent_started"
  | "llm_call"
  | "tool_call"
  | "tool_result"
  | "validation_error"
  | "agent_finished"
  | "sources_selected"
  | "research_requested"
  | "claim_verdict"
  | "budget_warning"
  | "degradation"
  | "run_finished"
  | "run_error";

export interface RunStartedData {
  text_sha256: string;
  text_len: number;
  source_host: string;
  schema_version: string;
  prompt_version: string;
  models: Record<string, string>;
}
export interface CacheHitData {
  age_s: number;
}
export type StageStatus = "started" | "ok" | "partial" | "failed" | "skipped";
export interface StageData {
  stage: Stage;
  status: StageStatus;
  duration_ms: number | null;
  detail: string | null;
}
export interface ClaimBrief {
  id: string;
  text: string;
  type: ClaimType;
  checkability_hint: Checkability;
  has_implied_conclusion: boolean;
}
export interface ClaimsExtractedData {
  claims: ClaimBrief[];
}
export interface AgentStartedData {
  agent: AgentName;
  tier: ModelTier;
  model: string;
  max_turns: number;
  round: number;
}
export interface LLMCallData {
  model: string;
  stop_reason: StopReason;
  usage: Usage;
  latency_ms: number;
  tool_call_names: string[];
  forced: boolean;
  downgraded: boolean;
}
/** §16.1: query+purpose for web_search; source_id(s)+domain for fetch_page; domains for credibility; keys otherwise. */
export interface ToolCallData {
  tool: string;
  call_id: string;
  args_preview: Record<string, unknown>;
}
export interface ToolResultData {
  tool: string;
  call_id: string;
  ok: boolean;
  summary: string;
  latency_ms: number;
  skipped: boolean;
}
export interface ValidationErrorData {
  tool: string;
  message: string;
  final_turn: boolean;
}
export interface AgentFinishedData {
  status: string;
  turns: number;
  tool_calls: number;
  usage: Usage;
  duration_ms: number;
  failure_reason: string | null;
  terminal_tool: string | null;
  lenient_text_submit: boolean;
}
export interface SourcesSelectedData {
  round: number;
  source_ids: string[];
  domains: string[];
  counter_evidence_found: boolean;
  dropped_low_credibility: number;
}
export interface ResearchRequestedData {
  round: number;
  target: string;
  missing: string;
  suggested_queries: string[];
  granted: boolean;
}
export interface ClaimVerdictData {
  claim_id: string;
  verdict: Verdict;
  verdict_basis: VerdictBasis;
  confidence: number;
  floor_applied: boolean;
  rule_agrees: boolean | null;
  error_flag: ErrorFlag | null;
}
export interface BudgetWarningData {
  dimension: "llm_calls" | "tokens" | "deadline";
  used: number;
  limit: number;
}
export interface DegradationData {
  flag: Degradation | ErrorFlag;
  detail: string;
}
export interface RunFinishedData {
  duration_ms: number;
  llm_calls: number;
  tool_calls: number;
  usage: Usage;
  estimated_cost_usd: number;
}
export interface RunErrorData {
  error: RequestErrorCode;
  detail: string;
}

/** Maps each event type to its `data` payload model (§7.3). */
export interface TraceDataByType {
  run_started: RunStartedData;
  cache_hit: CacheHitData;
  stage_started: StageData;
  stage_finished: StageData;
  claims_extracted: ClaimsExtractedData;
  agent_started: AgentStartedData;
  llm_call: LLMCallData;
  tool_call: ToolCallData;
  tool_result: ToolResultData;
  validation_error: ValidationErrorData;
  agent_finished: AgentFinishedData;
  sources_selected: SourcesSelectedData;
  research_requested: ResearchRequestedData;
  claim_verdict: ClaimVerdictData;
  budget_warning: BudgetWarningData;
  degradation: DegradationData;
  run_finished: RunFinishedData;
  run_error: RunErrorData;
}

interface TraceEventBase {
  seq: number;
  ts: string;
  request_id: string;
  stage: Stage | null;
  agent: AgentName | null;
  claim_id: string | null;
  turn: number | null;
  visibility: "public" | "internal";
}

/** Discriminated union on `type`; `data` is typed per event. */
export type TraceEvent = {
  [K in TraceEventType]: TraceEventBase & { type: K; data: TraceDataByType[K] };
}[TraceEventType];

export interface AgentRunSummary {
  agent: AgentName;
  claim_id: string | null;
  round: number;
  status: "completed" | "forced" | "defaulted" | "skipped";
  turns: number;
  tool_calls: number;
  usage: Usage;
  duration_ms: number;
  model: string;
  failure_reason: string | null;
}

export interface TraceSummary {
  llm_calls: number;
  tool_calls: number;
  usage: Usage;
  estimated_cost_usd: number;
  agent_runs: AgentRunSummary[];
  event_count: number;
  degradations: string[];
  models: Record<string, string>;
}

// ---------------------------------------------------------------- §7.4 domain
export interface QueryRecord {
  query: string;
  purpose: SearchPurpose;
  backend: SearchBackendName | null;
  result_count: number;
  new_source_ids: string[];
  issued_by: "seed" | "researcher" | "conflict_auditor";
  round: number;
  error: string | null;
  snapshot_hit: boolean | null;
}

export interface ContextAssessment {
  present: boolean;
  archetype: ContextArchetype | null;
  severity: number;
  missing_context: string | null;
  grounding_source_ids: string[];
  grounded: boolean;
}

export interface ScoredSource {
  source_id: string;
  url: string;
  title: string;
  snippet: string;
  domain: string;
  published_at: string | null;
  retrieved_at: string;
  credibility_score: number;
  relevance_score: number;
  recency_score: number;
  composite_score: number;
  role: Stance;
  core_stance: Stance;
  recency_estimated: boolean;
  summary: string;
  domain_unknown: boolean;
  credibility_tier: string;
  evidence_quote: string;
  stance_rationale: string;
}

export interface SourcePair {
  source_a_id: string;
  source_b_id: string;
  source_a_url: string;
  source_b_url: string;
  conflict_description: string;
}

export interface IntraConflictResult {
  claim_id: string;
  audited: boolean;
  intra_conflict: boolean;
  severity: number;
  kind: ConflictKind | null;
  conflict_pairs: SourcePair[];
  leaning: ConflictLeaning | null;
  adjudication_note: string | null;
  adjudication_source_ids: string[];
}

export interface ConflictPair {
  claim_a_id: string;
  claim_b_id: string;
  source_a_id: string;
  source_b_id: string;
  source_a_url: string;
  source_b_url: string;
  conflict_description: string;
  severity: number;
}

export interface EvidenceMetrics {
  claim_id: string;
  source_count: number;
  support_count: number;
  contradict_count: number;
  neutral_count: number;
  support_score: number;
  contradiction_score: number;
  core_support_score: number;
  core_contradiction_score: number;
  context_risk: number;
  intra_conflict_severity: number;
  max_cross_conflict_severity: number;
  avg_credibility: number;
  agreement_factor: number;
  confidence: number;
  any_domain_unknown: boolean;
  true_premise_signal: boolean;
}

export interface ReasoningChain {
  step_extraction: string;
  step_retrieval: string;
  step_ranking: string;
  step_context: string;
  step_conflict: string;
  step_metrics: string;
  step_verdict: string;
  arbiter_note: string | null;
}

export interface ClaimVerdict {
  // v1 fields
  claim_id: string;
  claim_text: string;
  verdict: Verdict;
  confidence: number;
  verdict_rule: string;
  reasoning_chain: ReasoningChain;
  sources: ScoredSource[];
  context_gap: string | null;
  error_flag: ErrorFlag | null;
  // v2 fields
  claim_type: ClaimType;
  verdict_basis: VerdictBasis;
  checkability: Checkability;
  advisory_verdict: Verdict | null;
  rule_agrees: boolean | null;
  floor_applied: boolean;
  confidence_source: "calibrated_llm" | "deterministic" | "none";
  judge_reasoning: string | null;
  missing_context: string | null;
  /** DESIGN §9, §0 wp7.5 — the checkable literal statement (from the Claim). */
  literal_core: string | null;
  /** DESIGN §9, §0 wp7.5 — the conclusion the text invites beyond the literal fact. */
  implied_conclusion: string | null;
  metrics: EvidenceMetrics | null;
  context: ContextAssessment | null;
  intra_conflict: IntraConflictResult | null;
  queries: QueryRecord[];
  research_rounds: number;
  degradations: string[];
  consistency_warnings: string[];
}

export interface VerificationResult {
  request_id: string;
  source_url: string;
  claims_processed: number;
  verdicts: ClaimVerdict[];
  inter_claim_conflicts: ConflictPair[];
  pipeline_duration_ms: number;
  cache_hit: boolean;
  timestamp: string;
  schema_version: "agentic-1";
  prompt_version: string;
  trace: TraceSummary;
}

// ---------------------------------------------------------------- §7.5 API
export interface VerifyOptions {
  max_claims?: number;
  include_internal_trace?: boolean;
}

export interface VerifyRequest {
  highlighted_text: string;
  source_url: string;
  options?: VerifyOptions | null;
}

export interface ErrorEnvelope {
  error: RequestErrorCode;
  detail: string;
  request_id: string;
  retry_after_seconds: number | null;
}
