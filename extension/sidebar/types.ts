// §7.1–§7.8, §6.5 — Frontend mirror of VerificationResult + postMessage contract types

export type ClaimType =
  | "economic"
  | "scientific"
  | "historical"
  | "political"
  | "medical"
  | "other";

export type SourceRole = "SUPPORTING" | "CONTRADICTING" | "NEUTRAL";

export type Verdict =
  | "VERIFIED"
  | "FALSE"
  | "DISPUTED"
  | "MISLEADING_CONTEXT"
  | "UNVERIFIABLE";

export interface RankedSource {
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
  role: SourceRole;
  recency_estimated: boolean;
  summary: string;
  domain_unknown: boolean;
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
  claim_id: string;
  claim_text: string;
  verdict: Verdict;
  confidence: number;
  verdict_rule: string;
  reasoning_chain: ReasoningChain;
  sources: RankedSource[];
  context_gap: string | null;
  error_flag: string | null;
}

export interface ConflictPair {
  claim_a_id: string;
  claim_b_id: string;
  source_a_url: string;
  source_b_url: string;
  conflict_description: string;
  severity: number;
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
}

// postMessage contract (§6.5)
export interface VerifyRequestMessage {
  type: "VERIFY_REQUEST";
  payload: {
    highlighted_text: string;
    source_url: string;
  };
}

export interface CloseSidebarMessage {
  type: "CLOSE_SIDEBAR";
}

export interface SidebarReadyMessage {
  type: "SIDEBAR_READY";
}

// Cross-origin iframes don't expose wheel events to the host page and Chrome
// scrolls the page underneath instead of the iframe. The content script catches
// the wheel over the sidebar and forwards the delta so the iframe scrolls itself.
export interface ScrollSidebarMessage {
  type: "SCROLL_SIDEBAR";
  deltaY: number;
}

export interface ContextMenuVerifyMessage {
  type: "CONTEXT_MENU_VERIFY";
  selectionText: string;
}

export type ContentToSidebarMessage = VerifyRequestMessage | ScrollSidebarMessage;
export type SidebarToContentMessage = CloseSidebarMessage | SidebarReadyMessage;
export type BackgroundToContentMessage = ContextMenuVerifyMessage;
