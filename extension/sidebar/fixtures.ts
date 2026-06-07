// §7.7, §7.8 — Sample VerificationResults for component and E2E tests

import type { VerificationResult, ClaimVerdict, RankedSource } from "./types";

const now = "2024-01-15T10:00:00Z";

function src(url: string, domain: string, cred: number, role: RankedSource["role"]): RankedSource {
  return {
    url, title: `Report from ${domain}`, snippet: "Evidence snippet of sufficient length to pass.",
    domain, published_at: now, retrieved_at: now,
    credibility_score: cred, relevance_score: 8.0, recency_score: 9.0,
    composite_score: 7.8, role, recency_estimated: false,
    summary: "Evidence snippet of sufficient length to pass.", domain_unknown: false,
  };
}

function chain(verdict: string) {
  return {
    step_extraction: "ECONOMIC claim. Verbatim span present.",
    step_retrieval: "24 sources retrieved via serper.",
    step_ranking: "Top 5 by composite score. Avg credibility 7.80.",
    step_context: "No context gap detected",
    step_conflict: "Intra-conflict: false, severity=0.00. Cross-conflicts: 0",
    step_metrics: "support=0.80, contradiction=0.10, context_risk=0.0, avg_credibility=7.80, confidence=0.78",
    step_verdict: `Rule: ${verdict} rule fired. LLM judge: ${verdict}. Final: ${verdict}`,
    arbiter_note: verdict === "DISPUTED" ? "Sources conflict methodologically; verdict retained." : null,
  };
}

function v(id: string, verdict: ClaimVerdict["verdict"], extra: Partial<ClaimVerdict> = {}): ClaimVerdict {
  return {
    claim_id: id,
    claim_text: `Sample ${verdict} claim text for fixture ${id}.`,
    verdict,
    confidence: 0.78,
    verdict_rule: `${verdict} rule fired`,
    reasoning_chain: chain(verdict),
    sources: [
      src("https://reuters.com/a", "reuters.com", 7.5, "SUPPORTING"),
      src("https://bls.gov/b", "bls.gov", 9.5, "SUPPORTING"),
      src("https://apnews.com/c", "apnews.com", 7.5, "NEUTRAL"),
    ],
    context_gap: verdict === "MISLEADING_CONTEXT" ? "Context missing: the base rate is not provided." : null,
    error_flag: null,
    ...extra,
  };
}

export const FIXTURE_ALL_VERDICTS: VerificationResult = {
  request_id: "req-fixture-1",
  source_url: "https://example.com/article",
  claims_processed: 6,
  verdicts: [
    v("c1", "VERIFIED"),
    v("c2", "FALSE"),
    v("c3", "DISPUTED"),
    v("c4", "MISLEADING_CONTEXT"),
    v("c5", "UNVERIFIABLE"),
    v("c6", "UNVERIFIABLE", { error_flag: "timeout", sources: [] }),
  ],
  inter_claim_conflicts: [],
  pipeline_duration_ms: 4200,
  cache_hit: false,
  timestamp: now,
};

export const FIXTURE_SINGLE_VERIFIED: VerificationResult = {
  ...FIXTURE_ALL_VERDICTS,
  request_id: "req-fixture-2",
  claims_processed: 1,
  verdicts: [v("c1", "VERIFIED")],
};
