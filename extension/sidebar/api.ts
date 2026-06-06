// §6.1, NFR-12, NFR-15, NFR-16 — Typed fetch wrapper for POST /api/verify

import type { VerificationResult } from "./types";

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL as string;

if (!BACKEND_URL) {
  console.error(
    "[ClaimTrace] VITE_BACKEND_URL is not set. " +
    "Set it in extension/.env before building."
  );
}

export class VerifyError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly retryAfterSeconds: number | null,
    public readonly errorCode: string | null,
  ) {
    super(message);
    this.name = "VerifyError";
  }
}

export async function verify(
  highlighted_text: string,
  source_url: string,
  signal: AbortSignal,
): Promise<VerificationResult> {
  const idempotencyKey = crypto.randomUUID();

  let response: Response;
  try {
    response = await fetch(`${BACKEND_URL}/api/verify`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": idempotencyKey,
      },
      // highlighted_text goes into the body ONLY — never interpolated into
      // a URL, log line, or any other string (NFR-12, NFR-20)
      body: JSON.stringify({ highlighted_text, source_url }),
      signal,
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") throw err;
    throw new VerifyError("Network request failed", 0, null, "network_error");
  }

  if (!response.ok) {
    let errorCode: string | null = null;
    let retryAfter: number | null = null;

    try {
      const body = await response.json() as { error?: string };
      errorCode = body.error ?? null;
    } catch {
      // Non-JSON error body — ignore
    }

    if (response.status === 429) {
      const retryHeader = response.headers.get("Retry-After");
      retryAfter = retryHeader ? parseInt(retryHeader, 10) : null;
    }

    throw new VerifyError(
      `Request failed with status ${response.status}`,
      response.status,
      retryAfter,
      errorCode,
    );
  }

  return response.json() as Promise<VerificationResult>;
}
