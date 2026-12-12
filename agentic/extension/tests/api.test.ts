// UT-UI-03 (fallback to verifyJson before the first event) and UT-UI-07 (abort closes the stream),
// plus terminal result/error events and envelope mapping.
import { describe, expect, it, vi } from "vitest";
import { ApiError, verifyJson, verifyStream } from "../src/sidebar/api";
import type { TraceEvent, VerifyRequest } from "../src/sidebar/types";
import {
  RESULT,
  TRACE_EVENTS,
  frame,
  fullStreamText,
  hangingStream,
  jsonResponse,
  sseResponse,
  streamOf,
} from "./helpers";

const REQ: VerifyRequest = {
  highlighted_text: "Country Z produces more solar power than any other nation.",
  source_url: "https://news.example.com/article/123",
};
const BASE = "http://api.test";

function fetchSeq(...responses: (Response | Error)[]) {
  const fn = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>();
  for (const r of responses) {
    if (r instanceof Error) fn.mockRejectedValueOnce(r);
    else fn.mockResolvedValueOnce(r);
  }
  return fn;
}

describe("verifyStream happy path", () => {
  it("streams trace events in order and resolves with the result frame", async () => {
    const fetchImpl = fetchSeq(sseResponse(streamOf(fullStreamText().match(/[\s\S]{1,37}/g)!)));
    const events: TraceEvent[] = [];
    const result = await verifyStream(REQ, (e) => events.push(e), new AbortController().signal, {
      apiBase: BASE,
      fetchImpl,
    });
    expect(result.request_id).toBe(RESULT.request_id);
    expect(events.map((e) => e.seq)).toEqual(TRACE_EVENTS.map((e) => e.seq));
    const [url, init] = fetchImpl.mock.calls[0]!;
    expect(url).toBe(`${BASE}/api/verify/stream`);
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual(REQ);
    expect((init?.headers as Record<string, string>).Accept).toBe("text/event-stream");
  });

  it("skips a malformed trace frame without failing", async () => {
    const body = frame("trace", "{not json") + frame("trace", TRACE_EVENTS[0]) + frame("result", RESULT);
    const events: TraceEvent[] = [];
    await verifyStream(REQ, (e) => events.push(e), new AbortController().signal, {
      apiBase: BASE,
      fetchImpl: fetchSeq(sseResponse(streamOf([body]))),
    });
    expect(events).toHaveLength(1);
  });

  it("an in-stream error event rejects with the envelope code (no fallback)", async () => {
    const body =
      frame("trace", TRACE_EVENTS[0]) +
      frame("error", {
        error: "no_claims",
        detail: "No checkable factual claims were found in the selected text.",
        request_id: "7f1c",
        retry_after_seconds: null,
      });
    const fetchImpl = fetchSeq(sseResponse(streamOf([body])));
    const err = await verifyStream(REQ, () => undefined, new AbortController().signal, {
      apiBase: BASE,
      fetchImpl,
    }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("no_claims");
    expect((err as ApiError).status).toBe(422);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("an error frame for llm_unavailable keeps retry_after_seconds", async () => {
    const body = frame("error", {
      error: "llm_unavailable",
      detail: "The language model is temporarily unavailable.",
      request_id: "x",
      retry_after_seconds: 30,
    });
    const err = (await verifyStream(REQ, () => undefined, new AbortController().signal, {
      apiBase: BASE,
      fetchImpl: fetchSeq(sseResponse(streamOf([body]))),
    }).catch((e: unknown) => e)) as ApiError;
    expect([err.code, err.status, err.retryAfterSeconds]).toEqual(["llm_unavailable", 503, 30]);
  });

  it("pre-run JSON envelope (429) rejects with retry_after and does not fall back", async () => {
    const fetchImpl = fetchSeq(
      jsonResponse(
        { error: "rate_limit_exceeded", detail: "Rate limit exceeded. Try again later.", request_id: "r", retry_after_seconds: 42 },
        429,
        { "Retry-After": "42" },
      ),
    );
    const err = (await verifyStream(REQ, () => undefined, new AbortController().signal, {
      apiBase: BASE,
      fetchImpl,
    }).catch((e: unknown) => e)) as ApiError;
    expect([err.code, err.status, err.retryAfterSeconds]).toEqual(["rate_limit_exceeded", 429, 42]);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("stream that breaks after events rejects stream_interrupted (no fallback)", async () => {
    const fetchImpl = fetchSeq(sseResponse(streamOf([frame("trace", TRACE_EVENTS[0])], { errorAfter: true })));
    const err = (await verifyStream(REQ, () => undefined, new AbortController().signal, {
      apiBase: BASE,
      fetchImpl,
    }).catch((e: unknown) => e)) as ApiError;
    expect(err.code).toBe("stream_interrupted");
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });
});

describe("UT-UI-03 fallback to verifyJson before the first event", () => {
  it("ut_ui_03_network_failure_falls_back", async () => {
    const fetchImpl = fetchSeq(new TypeError("Failed to fetch"), jsonResponse(RESULT));
    const onFallback = vi.fn();
    const result = await verifyStream(REQ, () => undefined, new AbortController().signal, {
      apiBase: BASE,
      fetchImpl,
      onFallback,
    });
    expect(result.request_id).toBe(RESULT.request_id);
    expect(onFallback).toHaveBeenCalledOnce();
    expect(fetchImpl.mock.calls[1]![0]).toBe(`${BASE}/api/verify`);
  });

  it("ut_ui_03_stream_errors_before_any_frame_falls_back", async () => {
    const fetchImpl = fetchSeq(sseResponse(streamOf([": ping\n\n"], { errorAfter: true })), jsonResponse(RESULT));
    const result = await verifyStream(REQ, () => undefined, new AbortController().signal, { apiBase: BASE, fetchImpl });
    expect(result.claims_processed).toBe(RESULT.claims_processed);
    expect(fetchImpl).toHaveBeenCalledTimes(2);
  });

  it("ut_ui_03_empty_stream_falls_back", async () => {
    const fetchImpl = fetchSeq(sseResponse(streamOf([])), jsonResponse(RESULT));
    await verifyStream(REQ, () => undefined, new AbortController().signal, { apiBase: BASE, fetchImpl });
    expect(fetchImpl).toHaveBeenCalledTimes(2);
  });

  it("ut_ui_03_non_event_stream_content_type_falls_back", async () => {
    const fetchImpl = fetchSeq(jsonResponse({ buffered: true }), jsonResponse(RESULT));
    await verifyStream(REQ, () => undefined, new AbortController().signal, { apiBase: BASE, fetchImpl });
    expect(fetchImpl.mock.calls[1]![0]).toBe(`${BASE}/api/verify`);
  });

  it("ut_ui_03_fallback_errors_surface_as_api_errors", async () => {
    const fetchImpl = fetchSeq(new TypeError("Failed to fetch"), new TypeError("Failed to fetch"));
    const err = (await verifyStream(REQ, () => undefined, new AbortController().signal, {
      apiBase: BASE,
      fetchImpl,
    }).catch((e: unknown) => e)) as ApiError;
    expect(err.code).toBe("network_error");
  });
});

describe("UT-UI-07 abort closes the stream", () => {
  it("ut_ui_07_abort_mid_stream_rejects_with_abort_error_and_cancels_reader", async () => {
    const cancelSpy = vi.fn();
    const body = hangingStream([frame("trace", TRACE_EVENTS[0])], cancelSpy);
    const controller = new AbortController();
    const events: TraceEvent[] = [];
    const fetchImpl = fetchSeq(sseResponse(body));
    const p = verifyStream(REQ, (e) => {
      events.push(e);
      controller.abort();
    }, controller.signal, { apiBase: BASE, fetchImpl });
    const err = await p.catch((e: unknown) => e);
    expect((err as Error).name).toBe("AbortError");
    expect(events).toHaveLength(1);
    expect(fetchImpl).toHaveBeenCalledTimes(1); // no fallback after abort
    expect(cancelSpy).toHaveBeenCalled(); // the underlying source was cancelled: connection closed
  });

  it("ut_ui_07_abort_signal_is_passed_to_fetch_and_abort_before_response_does_not_fall_back", async () => {
    const controller = new AbortController();
    const fetchImpl = vi.fn((_u: RequestInfo | URL, init?: RequestInit) => {
      expect(init?.signal).toBe(controller.signal);
      controller.abort();
      const e = new Error("aborted");
      e.name = "AbortError";
      return Promise.reject(e);
    });
    const err = await verifyStream(REQ, () => undefined, controller.signal, { apiBase: BASE, fetchImpl }).catch(
      (e: unknown) => e,
    );
    expect((err as Error).name).toBe("AbortError");
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });
});

describe("verifyJson", () => {
  it("maps a non-envelope 500 to internal_error and a 503 envelope to its code", async () => {
    const e1 = (await verifyJson(REQ, new AbortController().signal, {
      apiBase: BASE,
      fetchImpl: fetchSeq(new Response("oops", { status: 500 })),
    }).catch((e: unknown) => e)) as ApiError;
    expect(e1.code).toBe("internal_error");
    const e2 = (await verifyJson(REQ, new AbortController().signal, {
      apiBase: BASE,
      fetchImpl: fetchSeq(
        jsonResponse({ error: "service_busy", detail: "Server is busy. Try again shortly.", request_id: "r", retry_after_seconds: 10 }, 503),
      ),
    }).catch((e: unknown) => e)) as ApiError;
    expect([e2.code, e2.retryAfterSeconds]).toEqual(["service_busy", 10]);
  });
});
