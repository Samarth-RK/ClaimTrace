// UT-UI-05 — resultState error messages per code, the all-claims-failed message, retry_after text.
import { describe, expect, it } from "vitest";
import { ApiError, STATUS_BY_CODE } from "../src/sidebar/api";
import type { ApiErrorCode } from "../src/sidebar/api";
import {
  ERROR_MESSAGES,
  allClaimsFailedMessage,
  errorView,
  overallSummary,
  retryAfterText,
} from "../src/sidebar/resultState";
import type { ClaimVerdict, ErrorFlag } from "../src/sidebar/types";
import { ALL_FAILED, ALL_VERDICTS, RESULT, clone } from "./helpers";

function failed(flags: ErrorFlag[]): ClaimVerdict[] {
  return flags.map((f, i) => ({ ...clone(ALL_FAILED.verdicts[0]!), claim_id: `c${i + 1}`, error_flag: f }));
}

describe("UT-UI-05 resultState", () => {
  it("ut_ui_05_every_server_code_has_a_distinct_message", () => {
    const codes = Object.keys(STATUS_BY_CODE) as ApiErrorCode[];
    const messages = codes.map((c) => errorView(new ApiError(c, STATUS_BY_CODE[c as keyof typeof STATUS_BY_CODE], "x")).message);
    expect(new Set(messages).size).toBe(codes.length);
  });

  it.each<[ApiErrorCode, boolean, RegExp]>([
    ["language_not_supported", false, /English text only/],
    ["no_claims", false, /No checkable factual claims/],
    ["validation_error", false, /20 to 2,000 characters/],
    ["forbidden_origin", false, /ALLOWED_EXTENSION_ORIGIN/],
    ["rate_limit_exceeded", true, /Too many requests/],
    ["llm_unavailable", true, /temporarily unavailable/],
    ["service_busy", true, /busy/],
    ["not_ready", true, /starting up/],
    ["internal_error", true, /unexpected server error/],
    ["not_found", false, /does not point at a ClaimTrace server/],
    ["unauthorized", false, /unauthorized/],
    ["network_error", true, /Could not reach/],
    ["stream_interrupted", true, /connection dropped/],
    ["bad_response", true, /could not read/],
  ])("ut_ui_05_message_for_%s", (code, canRetry, re) => {
    const view = errorView(new ApiError(code, 0, "detail"));
    expect(view.message).toMatch(re);
    expect(view.canRetry).toBe(canRetry);
    expect(ERROR_MESSAGES[code].message).toBe(view.message);
  });

  it("ut_ui_05_retry_after_text", () => {
    expect(retryAfterText(null)).toBeNull();
    expect(retryAfterText(0)).toBeNull();
    expect(retryAfterText(1)).toBe("Please wait 1 second before retrying.");
    expect(retryAfterText(42)).toBe("Please wait 42 seconds before retrying.");
    expect(retryAfterText(600)).toBe("Please wait about 10 minutes before retrying.");
    const view = errorView(new ApiError("rate_limit_exceeded", 429, "x", 42));
    expect(view.retryAfter).toBe(42);
  });

  it("ut_ui_05_all_claims_failed_message", () => {
    expect(allClaimsFailedMessage([])).toBeNull();
    expect(allClaimsFailedMessage(RESULT.verdicts)).toBeNull();
    // one failed, one fine → normal list
    expect(allClaimsFailedMessage([...failed(["timeout"]), clone(RESULT.verdicts[0]!)])).toBeNull();
    expect(allClaimsFailedMessage(failed(["timeout", "timeout"]))).toBe("Verification timed out. Please try again.");
    expect(allClaimsFailedMessage(failed(["llm_unavailable"]))).toMatch(/language model was unavailable/);
    expect(allClaimsFailedMessage(failed(["source_error", "source_error"]))).toMatch(/web search services/);
    expect(allClaimsFailedMessage(failed(["timeout", "internal_error"]))).toBe(
      "We couldn't verify any of these claims. Please try again.",
    );
    expect(allClaimsFailedMessage(ALL_FAILED.verdicts)).toMatch(/timed out/);
  });

  it("ut_ui_05_unknown_errors_and_aborts", () => {
    expect(errorView(new Error("boom")).code).toBe("internal_error");
    const abort = new Error("a");
    abort.name = "AbortError";
    expect(errorView(abort).message).toMatch(/cancelled/);
  });

  it("overall summary picks the most concerning verdict", () => {
    const s = overallSummary(ALL_VERDICTS.verdicts);
    expect(s.headline).toBe("FALSE");
    expect(s.headlineText).toBe("1 of 5 claims false");
    expect(s.counts).toEqual({ VERIFIED: 1, FALSE: 1, DISPUTED: 1, MISLEADING_CONTEXT: 1, UNVERIFIABLE: 1 });
    expect(s.averageConfidence).toBeCloseTo((0.71 + 0.64 + 0.82 + 0.52 + 0.31) / 5);
    const single = overallSummary([clone(RESULT.verdicts[0]!)]);
    expect(single.headlineText).toBe("Verified");
    const mixed = overallSummary([...failed(["timeout"]), clone(RESULT.verdicts[0]!)]);
    expect([mixed.errored, mixed.headlineText]).toEqual([1, "Checked claims verified"]);
    expect(overallSummary(ALL_FAILED.verdicts).headline).toBeNull();
  });
});
