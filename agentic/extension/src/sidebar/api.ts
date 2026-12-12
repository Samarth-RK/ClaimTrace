// DESIGN §14.2–§14.4, §17.1, §17.2 — backend client.
// verifyStream() POSTs to /api/verify/stream and parses SSE frames from the fetch body;
// verifyJson() POSTs to /api/verify. If the stream fails before the first frame arrives
// (network / CORS / proxy buffering / not an event-stream), verifyStream falls back to
// verifyJson once. The highlighted text only ever travels in the request body.

import { getApiBase } from "../config";
import { readSSE } from "./sse";
import type {
  ErrorEnvelope,
  RequestErrorCode,
  TraceEvent,
  VerificationResult,
  VerifyRequest,
} from "./types";

/** Client-side failure codes that never come from the server envelope. */
export type ClientErrorCode = "network_error" | "stream_interrupted" | "bad_response";

export type ApiErrorCode = RequestErrorCode | ClientErrorCode;

// DESIGN §14.4 — HTTP status for each envelope code (used for in-stream `error` events).
export const STATUS_BY_CODE: Record<RequestErrorCode, number> = {
  validation_error: 422,
  language_not_supported: 422,
  no_claims: 422,
  forbidden_origin: 403,
  rate_limit_exceeded: 429,
  llm_unavailable: 503,
  service_busy: 503,
  not_ready: 503,
  internal_error: 500,
  not_found: 404,
  unauthorized: 401,
};

const SERVER_CODES = new Set<string>(Object.keys(STATUS_BY_CODE));

// DESIGN §14.4 — typed error carrying the envelope fields.
export class ApiError extends Error {
  readonly code: ApiErrorCode;
  readonly status: number;
  readonly retryAfterSeconds: number | null;
  readonly requestId: string | null;
  readonly detail: string;

  constructor(
    code: ApiErrorCode,
    status: number,
    detail: string,
    retryAfterSeconds: number | null = null,
    requestId: string | null = null,
  ) {
    super(`${code}: ${detail}`);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.detail = detail;
    this.retryAfterSeconds = retryAfterSeconds;
    this.requestId = requestId;
  }
}

export interface ApiOptions {
  /** Base URL override; defaults to getApiBase() (Options page → build-time → localhost). */
  apiBase?: string;
  fetchImpl?: typeof fetch;
}

export interface StreamOptions extends ApiOptions {
  /** Called once when the stream failed before any frame and the JSON fallback starts. */
  onFallback?: () => void;
}

// DESIGN §17.2 — AbortController cancellation is propagated, never swallowed.
export function isAbortError(err: unknown): boolean {
  return (
    typeof err === "object" && err !== null && (err as { name?: unknown }).name === "AbortError"
  );
}

function isErrorEnvelope(value: unknown): value is ErrorEnvelope {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return typeof v.error === "string" && SERVER_CODES.has(v.error);
}

// DESIGN §14.4 — envelope → ApiError (status inferred from the code when not given).
export function errorFromEnvelope(env: ErrorEnvelope, status?: number): ApiError {
  return new ApiError(
    env.error,
    status ?? STATUS_BY_CODE[env.error],
    typeof env.detail === "string" ? env.detail : "",
    typeof env.retry_after_seconds === "number" ? env.retry_after_seconds : null,
    typeof env.request_id === "string" ? env.request_id : null,
  );
}

// DESIGN §14.4 — non-2xx response → ApiError (Retry-After header as a fallback).
async function errorFromResponse(res: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  const header = res.headers.get("Retry-After");
  const headerRetry = header !== null && /^\d+$/.test(header.trim()) ? Number(header) : null;
  const headerId = res.headers.get("X-Request-ID");
  if (isErrorEnvelope(body)) {
    const err = errorFromEnvelope(body, res.status);
    if (err.retryAfterSeconds === null && headerRetry !== null) {
      return new ApiError(err.code, err.status, err.detail, headerRetry, err.requestId ?? headerId);
    }
    return err;
  }
  const code: ApiErrorCode =
    res.status === 429
      ? "rate_limit_exceeded"
      : res.status === 503
        ? "service_busy"
        : res.status >= 500
          ? "internal_error"
          : "bad_response";
  return new ApiError(code, res.status, `HTTP ${res.status}`, headerRetry, headerId);
}

function requestInit(req: VerifyRequest, accept: string, signal: AbortSignal): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: accept },
    body: JSON.stringify(req),
    signal,
    credentials: "omit",
    cache: "no-store",
  };
}

// DESIGN §14.2 — POST /api/verify → VerificationResult.
export async function verifyJson(
  req: VerifyRequest,
  signal: AbortSignal,
  opts: ApiOptions = {},
): Promise<VerificationResult> {
  const base = opts.apiBase ?? (await getApiBase());
  const doFetch = opts.fetchImpl ?? fetch;
  let res: Response;
  try {
    res = await doFetch(`${base}/api/verify`, requestInit(req, "application/json", signal));
  } catch (err) {
    if (isAbortError(err)) throw err;
    throw new ApiError("network_error", 0, "Network request failed");
  }
  if (!res.ok) throw await errorFromResponse(res);
  try {
    return (await res.json()) as VerificationResult;
  } catch (err) {
    if (isAbortError(err)) throw err;
    throw new ApiError("bad_response", res.status, "Response was not valid JSON");
  }
}

// DESIGN §14.3, §17.2 — POST /api/verify/stream; trace events go to onEvent in order.
// Resolves with the `result` frame; rejects with ApiError for an `error` frame.
export async function verifyStream(
  req: VerifyRequest,
  onEvent: (event: TraceEvent) => void,
  signal: AbortSignal,
  opts: StreamOptions = {},
): Promise<VerificationResult> {
  const base = opts.apiBase ?? (await getApiBase());
  const doFetch = opts.fetchImpl ?? fetch;
  const fallback = (): Promise<VerificationResult> => {
    opts.onFallback?.();
    return verifyJson(req, signal, { ...opts, apiBase: base });
  };

  let res: Response;
  try {
    res = await doFetch(`${base}/api/verify/stream`, requestInit(req, "text/event-stream", signal));
  } catch (err) {
    if (isAbortError(err)) throw err;
    return fallback();
  }
  // Pre-run failures (validation, origin, rate limit, busy) arrive as a JSON envelope: no fallback.
  if (!res.ok) throw await errorFromResponse(res);
  const contentType = res.headers.get("Content-Type") ?? "";
  if (!res.body || !contentType.includes("text/event-stream")) {
    try {
      await res.body?.cancel();
    } catch {
      // ignore
    }
    return fallback();
  }

  // Mutable holder: closure assignments defeat TS narrowing on plain `let`s.
  const st: { gotFrame: boolean; result: VerificationResult | null; failure: ApiError | null } = {
    gotFrame: false,
    result: null,
    failure: null,
  };

  try {
    await readSSE(
      res.body,
      (msg) => {
        if (st.result || st.failure) return; // the stream ends after exactly one result/error
        st.gotFrame = true;
        if (msg.event === "trace") {
          let event: TraceEvent;
          try {
            event = JSON.parse(msg.data) as TraceEvent;
          } catch {
            return; // a malformed trace frame is skipped, never fatal
          }
          onEvent(event);
        } else if (msg.event === "result") {
          try {
            st.result = JSON.parse(msg.data) as VerificationResult;
          } catch {
            st.failure = new ApiError("bad_response", 200, "Result frame was not valid JSON");
          }
        } else if (msg.event === "error") {
          let body: unknown = null;
          try {
            body = JSON.parse(msg.data);
          } catch {
            body = null;
          }
          st.failure = isErrorEnvelope(body)
            ? errorFromEnvelope(body)
            : new ApiError("internal_error", 500, "Unexpected server error.");
        }
      },
      signal,
    );
  } catch (err) {
    if (isAbortError(err) || signal.aborted) throw err;
    if (st.result) return st.result;
    if (st.failure) throw st.failure;
    if (!st.gotFrame) return fallback();
    throw new ApiError("stream_interrupted", 0, "The live stream was interrupted.");
  }

  if (st.result) return st.result;
  if (st.failure) throw st.failure;
  if (!st.gotFrame) return fallback();
  throw new ApiError("stream_interrupted", 0, "The live stream ended before a result arrived.");
}
