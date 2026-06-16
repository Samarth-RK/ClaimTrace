// SEC-04 / NFR-16 — the sidebar's message handler must only act on messages from
// its own embedder, ignoring messages from any other window/frame. This
// reproduces the exact predicate used in extension/sidebar/main.tsx:
//
//   if (event.source !== window.parent) return;          // NFR-16 (sender identity)
//   if (msg?.type !== "VERIFY_REQUEST") return;
//   runVerification(msg.payload.highlighted_text, msg.payload.source_url);
//
// Why SENDER IDENTITY, not origin equality: VERIFY_REQUEST is posted by content.js,
// which runs in the HOST PAGE's context, so event.origin is the page origin (e.g.
// https://en.wikipedia.org), never the extension origin. The trust boundary for an
// embedded iframe is therefore "did this come from my immediate parent frame".
// The content.ts half (which validates the extension origin on the messages IT
// receives from the iframe) is covered by the Phase 7 origin guard.
import { beforeEach, describe, expect, it, vi } from "vitest";

// Stand-in for window.parent (the sidebar's embedder) and a foreign window.
const PARENT = { name: "parent" } as unknown as Window;
const FOREIGN = { name: "foreign" } as unknown as Window;

function makeHandler(onVerify: (p: { highlighted_text: string; source_url: string }) => void) {
  return (event: MessageEvent) => {
    if (event.source !== PARENT) return; // NFR-16 sender-identity guard
    const msg = event.data;
    if (msg?.type !== "VERIFY_REQUEST") return;
    onVerify(msg.payload);
  };
}

describe("SEC-04: sidebar only acts on messages from its embedder", () => {
  let onVerify: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    onVerify = vi.fn();
  });

  it("ignores a VERIFY_REQUEST from a foreign window/frame", () => {
    const handler = makeHandler(onVerify);
    handler({
      source: FOREIGN,
      origin: "https://evil.com",
      data: { type: "VERIFY_REQUEST", payload: { highlighted_text: "x", source_url: "y" } },
    } as unknown as MessageEvent);
    expect(onVerify).not.toHaveBeenCalled();
  });

  it("ignores a non-VERIFY_REQUEST message even from the parent", () => {
    const handler = makeHandler(onVerify);
    handler({
      source: PARENT,
      origin: "https://en.wikipedia.org",
      data: { type: "SOMETHING_ELSE", payload: {} },
    } as unknown as MessageEvent);
    expect(onVerify).not.toHaveBeenCalled();
  });

  it("accepts a VERIFY_REQUEST from the parent frame (the page origin is irrelevant)", () => {
    const handler = makeHandler(onVerify);
    handler({
      source: PARENT,
      origin: "https://en.wikipedia.org",
      data: { type: "VERIFY_REQUEST", payload: { highlighted_text: "x", source_url: "y" } },
    } as unknown as MessageEvent);
    expect(onVerify).toHaveBeenCalledOnce();
  });
});
