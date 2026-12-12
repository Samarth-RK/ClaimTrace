// DESIGN §14.4, §17.3 — v1 result-state logic ported (v1: extension/sidebar/lib/resultState.ts
// + main.tsx mapError): user-facing text per error code, the all-claims-failed message,
// the retry-after text, and the overall summary across claim verdicts.

import { ApiError, isAbortError } from "./api";
import type { ApiErrorCode } from "./api";
import type { ClaimVerdict, ErrorFlag, Verdict } from "./types";

export interface ErrorView {
  code: ApiErrorCode;
  message: string;
  retryAfter: number | null;
  canRetry: boolean;
}

// DESIGN §14.4 — one message per code; `canRetry` false where retrying cannot help.
export const ERROR_MESSAGES: Record<ApiErrorCode, { message: string; canRetry: boolean }> = {
  validation_error: {
    message: "The selection could not be sent for checking. Select 20 to 2,000 characters and try again.",
    canRetry: false,
  },
  language_not_supported: {
    message: "ClaimTrace currently supports English text only.",
    canRetry: false,
  },
  no_claims: {
    message: "No checkable factual claims were found in your selection.",
    canRetry: false,
  },
  forbidden_origin: {
    message:
      "The ClaimTrace server rejected this extension. Check the backend URL in the extension options and the server's ALLOWED_EXTENSION_ORIGIN.",
    canRetry: false,
  },
  rate_limit_exceeded: {
    message: "Too many requests. Please wait before trying again.",
    canRetry: true,
  },
  llm_unavailable: {
    message: "The language model is temporarily unavailable. Please try again in a moment.",
    canRetry: true,
  },
  service_busy: {
    message: "The server is busy checking other claims. Please try again shortly.",
    canRetry: true,
  },
  not_ready: {
    message: "The ClaimTrace server is starting up. Please try again shortly.",
    canRetry: true,
  },
  internal_error: {
    message: "Verification failed because of an unexpected server error. Please try again.",
    canRetry: true,
  },
  not_found: {
    message:
      "The backend URL does not point at a ClaimTrace server. Check the backend URL in the extension options.",
    canRetry: false,
  },
  unauthorized: {
    message: "The ClaimTrace server refused the request as unauthorized.",
    canRetry: false,
  },
  network_error: {
    message:
      "Could not reach the ClaimTrace server. Check your connection and the backend URL in the extension options.",
    canRetry: true,
  },
  stream_interrupted: {
    message: "The connection dropped before verification finished. Please try again.",
    canRetry: true,
  },
  bad_response: {
    message: "The server sent a response ClaimTrace could not read. Please try again.",
    canRetry: true,
  },
};

// DESIGN §17.3 — any thrown value → ErrorView. AbortError is the caller's concern.
export function errorView(err: unknown): ErrorView {
  if (err instanceof ApiError) {
    const entry = ERROR_MESSAGES[err.code] ?? ERROR_MESSAGES.internal_error;
    return {
      code: err.code,
      message: entry.message,
      retryAfter: err.retryAfterSeconds,
      canRetry: entry.canRetry,
    };
  }
  if (isAbortError(err)) {
    return { code: "network_error", message: "Verification was cancelled.", retryAfter: null, canRetry: true };
  }
  return {
    code: "internal_error",
    message: ERROR_MESSAGES.internal_error.message,
    retryAfter: null,
    canRetry: true,
  };
}

// DESIGN §17.3 — "the 429 message shows retry_after_seconds".
export function retryAfterText(seconds: number | null): string | null {
  if (seconds === null || !Number.isFinite(seconds) || seconds <= 0) return null;
  const s = Math.ceil(seconds);
  if (s < 60) return `Please wait ${s} second${s === 1 ? "" : "s"} before retrying.`;
  const m = Math.ceil(s / 60);
  return `Please wait about ${m} minute${m === 1 ? "" : "s"} before retrying.`;
}

/**
 * DESIGN §17.3 / v1 FR-35 — when EVERY claim failed (each verdict carries an error_flag),
 * the sidebar shows one top-level Retry instead of N error cards. Returns null otherwise.
 */
export function allClaimsFailedMessage(verdicts: readonly ClaimVerdict[]): string | null {
  if (verdicts.length === 0 || !verdicts.every((v) => v.error_flag)) return null;
  const flags = new Set(verdicts.map((v) => v.error_flag));
  if (flags.size === 1) {
    if (flags.has("timeout")) return "Verification timed out. Please try again.";
    if (flags.has("llm_unavailable"))
      return "The language model was unavailable for every claim. Please try again in a moment.";
    if (flags.has("source_error"))
      return "The web search services could not be reached for any claim. Please try again.";
    if (flags.has("budget_exhausted"))
      return "This check ran out of its time or token budget. Please try again with a shorter selection.";
  }
  return "We couldn't verify any of these claims. Please try again.";
}

// DESIGN §17.3 — plain-English text per per-claim error flag (ErrorCard).
export const ERROR_FLAG_TEXT: Record<ErrorFlag, string> = {
  timeout: "This claim took too long to check.",
  source_error: "The web search services could not be reached for this claim.",
  llm_unavailable: "The language model was unavailable while checking this claim.",
  llm_parse_error: "The model's answer for this claim could not be read.",
  llm_validation_error: "The model's answer for this claim failed validation.",
  llm_refusal: "The model declined to assess this claim.",
  budget_exhausted: "The request ran out of budget before this claim was finished.",
  internal_error: "An unexpected error occurred while checking this claim.",
};

// DESIGN §17.3 — verdict labels (colour always paired with text).
export const VERDICT_LABEL: Record<Verdict, string> = {
  VERIFIED: "Verified",
  FALSE: "False",
  DISPUTED: "Disputed",
  MISLEADING_CONTEXT: "Misleading",
  UNVERIFIABLE: "Unverifiable",
};

export const VERDICT_MEANING: Record<Verdict, string> = {
  VERIFIED: "Credible sources support this claim.",
  FALSE: "Credible sources contradict this claim.",
  DISPUTED: "Credible sources disagree about this claim.",
  MISLEADING_CONTEXT: "The literal statement may hold, but it leaves out context that changes what it implies.",
  UNVERIFIABLE: "There is not enough credible evidence to decide either way.",
};

/** Most-concerning-first order used for the overall headline. */
const SEVERITY: readonly Verdict[] = ["FALSE", "MISLEADING_CONTEXT", "DISPUTED", "UNVERIFIABLE", "VERIFIED"];

export interface OverallSummary {
  /** The most concerning verdict among claims that did not error, or null if all errored. */
  headline: Verdict | null;
  headlineText: string;
  counts: Record<Verdict, number>;
  errored: number;
  /** Mean confidence (0..1) of non-errored claims, or null. */
  averageConfidence: number | null;
}

// DESIGN §17.1 — overall view shown above the per-claim cards.
export function overallSummary(verdicts: readonly ClaimVerdict[]): OverallSummary {
  const counts: Record<Verdict, number> = {
    VERIFIED: 0,
    FALSE: 0,
    DISPUTED: 0,
    MISLEADING_CONTEXT: 0,
    UNVERIFIABLE: 0,
  };
  const ok = verdicts.filter((v) => !v.error_flag);
  ok.forEach((v) => {
    counts[v.verdict] += 1;
  });
  const headline = SEVERITY.find((v) => counts[v] > 0) ?? null;
  const n = ok.length;
  const total = verdicts.length;
  let headlineText: string;
  if (headline === null) headlineText = "No claim could be checked";
  else if (n === 1 && total === 1) headlineText = VERDICT_LABEL[headline];
  else if (headline === "VERIFIED") headlineText = n === total ? "All claims verified" : "Checked claims verified";
  else if (headline === "FALSE") headlineText = `${counts.FALSE} of ${total} claims false`;
  else if (headline === "MISLEADING_CONTEXT")
    headlineText = `${counts.MISLEADING_CONTEXT} of ${total} claims misleading`;
  else if (headline === "DISPUTED") headlineText = `${counts.DISPUTED} of ${total} claims disputed`;
  else headlineText = `${counts.UNVERIFIABLE} of ${total} claims unverifiable`;
  const averageConfidence = n > 0 ? ok.reduce((s, v) => s + v.confidence, 0) / n : null;
  return { headline, headlineText, counts, errored: total - n, averageConfidence };
}

/** 0.712 → "71%". */
export function pct(x: number): string {
  return `${Math.round(Math.max(0, Math.min(1, x)) * 100)}%`;
}
