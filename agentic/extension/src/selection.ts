// DESIGN §17.1 — selection capture rules (20..2000 chars after normalisation; v1 FR-1..FR-5).
import { MAX_SELECTION, MIN_SELECTION } from "./messages";

// DESIGN §17.1 — strip markup and collapse whitespace.
export function normalizeSelection(raw: string): string {
  return raw.replace(/<[^>]*>/g, "").replace(/\s+/g, " ").trim();
}

export type SelectionCheck =
  | { ok: true; text: string }
  | { ok: false; reason: "empty" | "too_short" | "too_long"; message: string };

// DESIGN §17.1 — accept or explain.
export function checkSelection(raw: string): SelectionCheck {
  const text = normalizeSelection(raw);
  if (text.length === 0)
    return { ok: false, reason: "empty", message: "ClaimTrace: highlight the text you want to check first." };
  if (text.length < MIN_SELECTION)
    return {
      ok: false,
      reason: "too_short",
      message: `ClaimTrace: select at least ${MIN_SELECTION} characters to verify a claim.`,
    };
  if (text.length > MAX_SELECTION)
    return {
      ok: false,
      reason: "too_long",
      message: "ClaimTrace: please select a shorter passage (max 2,000 characters).",
    };
  return { ok: true, text };
}

// DESIGN §7.5 (+ AUDIT-SEC-L-4) — absolute http(s) URL; only origin + path are sent: query
// strings (tokens, session ids, search terms) and fragments never leave the page.
export function pageUrl(href: string): string {
  try {
    const u = new URL(href);
    return `${u.origin}${u.pathname}`;
  } catch {
    return href;
  }
}
