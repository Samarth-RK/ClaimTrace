// Test helpers: byte streams, SSE frame builders, fixture loaders.
import traceStream from "./fixtures/trace_stream.json";
import verificationResult from "./fixtures/verification_result.json";
import allVerdicts from "./fixtures/all_verdicts_result.json";
import allFailed from "./fixtures/all_failed_result.json";
import type { TraceEvent, VerificationResult } from "../src/sidebar/types";

export const TRACE_EVENTS = traceStream as unknown as TraceEvent[];
export const RESULT = verificationResult as unknown as VerificationResult;
export const ALL_VERDICTS = allVerdicts as unknown as VerificationResult;
export const ALL_FAILED = allFailed as unknown as VerificationResult;

export function clone<T>(x: T): T {
  return JSON.parse(JSON.stringify(x)) as T;
}

/** A ReadableStream that emits the given string chunks as UTF-8 bytes. */
export function streamOf(chunks: string[], opts: { errorAfter?: boolean } = {}): ReadableStream<Uint8Array> {
  const enc = new TextEncoder();
  let i = 0;
  return new ReadableStream<Uint8Array>({
    pull(controller) {
      if (i < chunks.length) {
        controller.enqueue(enc.encode(chunks[i++]));
      } else if (opts.errorAfter) {
        controller.error(new TypeError("network error"));
      } else {
        controller.close();
      }
    },
  });
}

/** A stream that emits chunks and then stays open until the signal aborts. */
export function hangingStream(chunks: string[], onCancel?: () => void): ReadableStream<Uint8Array> {
  const enc = new TextEncoder();
  let i = 0;
  return new ReadableStream<Uint8Array>({
    cancel() {
      onCancel?.();
    },
    pull(controller) {
      if (i < chunks.length) controller.enqueue(enc.encode(chunks[i++]));
      else return new Promise<void>(() => undefined);
      return undefined;
    },
  });
}

export function frame(event: string, data: unknown, id?: number): string {
  const json = typeof data === "string" ? data : JSON.stringify(data);
  return `event: ${event}\n${id !== undefined ? `id: ${id}\n` : ""}data: ${json}\n\n`;
}

export function sseResponse(body: ReadableStream<Uint8Array>, status = 200): Response {
  return new Response(body, {
    status,
    headers: { "Content-Type": "text/event-stream; charset=utf-8", "X-Request-ID": "7f1c" },
  });
}

export function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

/** Full happy-path SSE body: every fixture trace event then the result. */
export function fullStreamText(): string {
  return TRACE_EVENTS.map((e) => frame("trace", e, e.seq)).join(": ping\n\n") + frame("result", RESULT);
}
