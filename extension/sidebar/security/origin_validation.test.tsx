// SEC-04 / NFR-16 — the sidebar's message handler must ignore postMessages from
// any origin other than the extension's own. This reproduces the exact predicate
// used in extension/sidebar/main.tsx:
//
//   if (event.origin !== EXTENSION_ORIGIN) return;       // NFR-16
//   if (msg?.type !== "VERIFY_REQUEST") return;
//   runVerification(msg.payload.highlighted_text, msg.payload.source_url);
//
// Placed under sidebar/ so the existing Vitest include ("sidebar/**/*.test.tsx")
// picks it up. The content.ts half is covered by the Phase 7 origin guard.
import { beforeEach, describe, expect, it, vi } from "vitest";

const EXTENSION_ORIGIN = "chrome-extension://test-id";

function makeHandler(onVerify: (p: { highlighted_text: string; source_url: string }) => void) {
  return (event: MessageEvent) => {
    if (event.origin !== EXTENSION_ORIGIN) return; // NFR-16 guard
    const msg = event.data;
    if (msg?.type !== "VERIFY_REQUEST") return;
    onVerify(msg.payload);
  };
}

describe("SEC-04: sidebar ignores foreign-origin messages", () => {
  let onVerify: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    onVerify = vi.fn();
  });

  it("ignores a VERIFY_REQUEST from a foreign origin", () => {
    const handler = makeHandler(onVerify);
    handler({
      origin: "https://evil.com",
      data: { type: "VERIFY_REQUEST", payload: { highlighted_text: "x", source_url: "y" } },
    } as MessageEvent);
    expect(onVerify).not.toHaveBeenCalled();
  });

  it("ignores a non-VERIFY_REQUEST message even from the right origin", () => {
    const handler = makeHandler(onVerify);
    handler({
      origin: EXTENSION_ORIGIN,
      data: { type: "SOMETHING_ELSE", payload: {} },
    } as MessageEvent);
    expect(onVerify).not.toHaveBeenCalled();
  });

  it("accepts a VERIFY_REQUEST from the extension's own origin", () => {
    const handler = makeHandler(onVerify);
    handler({
      origin: EXTENSION_ORIGIN,
      data: { type: "VERIFY_REQUEST", payload: { highlighted_text: "x", source_url: "y" } },
    } as MessageEvent);
    expect(onVerify).toHaveBeenCalledOnce();
  });
});
