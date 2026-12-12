// AUDIT-SEC-M-3 — the sidebar can only be driven through the background nonce handshake:
// a page that frames sidebar/index.html and posts VERIFY_REQUEST gets nothing.
// AUDIT-SEC-L-4 — page URL without query; http backends only on loopback.
import { describe, expect, it, vi } from "vitest";
import { act, render, waitFor } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { App } from "../src/sidebar/App";
import type { ClaimRequestFn, VerifyFn } from "../src/sidebar/App";
import { RequestStash, handleRuntimeMessage, readNonce } from "../src/backgroundRouter";
import type { BackgroundDeps } from "../src/backgroundRouter";
import { pageUrl } from "../src/selection";
import { normalizeApiBase } from "../src/config";
import { RESULT } from "./helpers";
import type { VerifyRequest } from "../src/sidebar/types";

const REQ: VerifyRequest = {
  highlighted_text: "Country Z produces more solar power than any other nation.",
  source_url: "https://news.example.com/article/123",
};
const EXT_ID = "abcdefghijklmnop";
const SIDEBAR_URL = `chrome-extension://${EXT_ID}/sidebar/index.html#req=nonce0001`;

function verifyFn(): VerifyFn {
  return vi.fn<VerifyFn>(async () => RESULT);
}

describe("AUDIT-SEC-M-3 sidebar handshake", () => {
  it("ignores VERIFY_REQUEST posted by the parent window (any origin)", async () => {
    // Simulate being framed by a hostile page: window.parent is another window.
    const hostile = { postMessage: vi.fn() } as unknown as Window;
    const original = Object.getOwnPropertyDescriptor(window, "parent");
    Object.defineProperty(window, "parent", { configurable: true, value: hostile });
    try {
      const verify = verifyFn();
      render(<App verify={verify} claimRequest={async () => null} nonce={null} />);
      act(() => {
        window.dispatchEvent(
          new MessageEvent("message", {
            data: { type: "VERIFY_REQUEST", payload: REQ },
            source: hostile as unknown as MessageEventSource,
            origin: "https://evil.example",
          }),
        );
      });
      await new Promise((r) => setTimeout(r, 10));
      expect(verify).not.toHaveBeenCalled();
    } finally {
      if (original) Object.defineProperty(window, "parent", original);
    }
  });

  it("starts only with a request claimed from the background by its nonce", async () => {
    const verify = verifyFn();
    const claim = vi.fn<ClaimRequestFn>(async () => ({ request: REQ, parentOrigin: "https://news.example.com" }));
    render(<App verify={verify} claimRequest={claim} nonce="nonce0001" />);
    await waitFor(() => expect(verify).toHaveBeenCalledTimes(1));
    expect(claim).toHaveBeenCalledWith("nonce0001");
    expect(vi.mocked(verify).mock.calls[0]![0]).toEqual(REQ);
  });

  it("does nothing without a nonce or when the claim is refused", async () => {
    const verify = verifyFn();
    const claim = vi.fn<ClaimRequestFn>(async () => null);
    render(<App verify={verify} claimRequest={claim} nonce="forged" />);
    await waitFor(() => expect(claim).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 10));
    expect(verify).not.toHaveBeenCalled();
  });

  it("posts CLOSE_SIDEBAR to the page origin, never '*', once known", async () => {
    const spy = vi.spyOn(window.parent, "postMessage");
    const claim: ClaimRequestFn = async () => ({ request: REQ, parentOrigin: "https://news.example.com" });
    const { getByRole } = render(<App verify={() => new Promise(() => undefined)} claimRequest={claim} nonce="nonce0001" />);
    await waitFor(() => expect(getByRole("button", { name: "Close ClaimTrace sidebar" })).toBeInTheDocument());
    await new Promise((r) => setTimeout(r, 10));
    act(() => getByRole("button", { name: "Close ClaimTrace sidebar" }).click());
    for (const call of spy.mock.calls) expect(call[1]).not.toBe("*");
    spy.mockRestore();
  });

  it("readNonce accepts only #req=<token>", () => {
    expect(readNonce("#req=0123456789abcdef0123456789abcdef")).toBe("0123456789abcdef0123456789abcdef");
    expect(readNonce("")).toBeNull();
    expect(readNonce("#req=../../x")).toBeNull();
    expect(readNonce("#other=1")).toBeNull();
  });
});

describe("AUDIT-SEC-M-3 background stash", () => {
  const deps = (stash: RequestStash): BackgroundDeps => ({
    executeScript: vi.fn(),
    readSelection: vi.fn(),
    sendToTab: vi.fn(),
    openOptionsPage: vi.fn(),
    stash,
  });

  it("content script stashes, the sidebar in the same tab claims it exactly once", () => {
    const stash = new RequestStash(() => 1000);
    const d = deps(stash);
    const content = { id: EXT_ID, tab: { id: 7 }, url: "https://news.example.com/article/123", frameId: 0 };
    expect(
      handleRuntimeMessage(d, { type: "CT_STASH_REQUEST", nonce: "nonce0001", payload: REQ }, content, EXT_ID, () => undefined),
    ).toBe(true);
    const replies: unknown[] = [];
    const sidebar = { id: EXT_ID, tab: { id: 7 }, url: SIDEBAR_URL };
    handleRuntimeMessage(d, { type: "CT_CLAIM_REQUEST", nonce: "nonce0001" }, sidebar, EXT_ID, (r) => replies.push(r));
    handleRuntimeMessage(d, { type: "CT_CLAIM_REQUEST", nonce: "nonce0001" }, sidebar, EXT_ID, (r) => replies.push(r));
    expect(replies[0]).toEqual({ request: REQ, parentOrigin: "https://news.example.com" });
    expect(replies[1]).toBeNull();
  });

  it("refuses claims from another tab, from non-sidebar senders and after expiry", () => {
    let now = 0;
    const stash = new RequestStash(() => now, 1000);
    const d = deps(stash);
    const content = { id: EXT_ID, tab: { id: 7 }, url: "https://news.example.com/a", frameId: 0 };
    for (const nonce of ["nonce-aaa", "nonce-bbb", "nonce-ccc"])
      handleRuntimeMessage(d, { type: "CT_STASH_REQUEST", nonce, payload: REQ }, content, EXT_ID, () => undefined);
    const out: unknown[] = [];
    const reply = (r: unknown) => out.push(r);
    handleRuntimeMessage(d, { type: "CT_CLAIM_REQUEST", nonce: "nonce-aaa" }, { id: EXT_ID, tab: { id: 8 }, url: SIDEBAR_URL }, EXT_ID, reply);
    handleRuntimeMessage(d, { type: "CT_CLAIM_REQUEST", nonce: "nonce-bbb" }, { id: EXT_ID, tab: { id: 7 }, url: "https://evil.example/" }, EXT_ID, reply);
    now = 5000;
    handleRuntimeMessage(d, { type: "CT_CLAIM_REQUEST", nonce: "nonce-ccc" }, { id: EXT_ID, tab: { id: 7 }, url: SIDEBAR_URL }, EXT_ID, reply);
    expect(out).toEqual([null, null, null]);
  });

  it("rejects stashes that are not from a content script in a tab, or malformed", () => {
    const stash = new RequestStash(() => 0);
    const d = deps(stash);
    const reply = vi.fn();
    expect(handleRuntimeMessage(d, { type: "CT_STASH_REQUEST", nonce: "nonce-zzz", payload: REQ }, { id: "other" }, EXT_ID, reply)).toBe(false);
    handleRuntimeMessage(d, { type: "CT_STASH_REQUEST", nonce: "nonce-zzz", payload: { highlighted_text: 1 } }, { id: EXT_ID, tab: { id: 1 }, url: "https://a/" }, EXT_ID, reply);
    expect(stash.size).toBe(0);
  });
});

describe("AUDIT-SEC-M-3 manifest", () => {
  it("only the sidebar document is web-accessible", () => {
    const manifest = JSON.parse(readFileSync(resolve(__dirname, "../manifest.json"), "utf-8")) as {
      web_accessible_resources: { resources: string[] }[];
    };
    expect(manifest.web_accessible_resources).toHaveLength(1);
    expect(manifest.web_accessible_resources[0]!.resources).toEqual(["sidebar/index.html"]);
  });
});

describe("AUDIT-SEC-L-4", () => {
  it("page URL keeps only origin + path", () => {
    expect(pageUrl("https://a.example/x?session=SECRET#frag")).toBe("https://a.example/x");
  });
  it("http backends are allowed on loopback only", () => {
    expect(normalizeApiBase("http://localhost:8000")).toBe("http://localhost:8000");
    expect(normalizeApiBase("http://127.0.0.1:8000/")).toBe("http://127.0.0.1:8000");
    expect(normalizeApiBase("http://[::1]:8000")).toBe("http://[::1]:8000");
    expect(normalizeApiBase("http://api.example.com")).toBeNull();
    expect(normalizeApiBase("https://api.example.com")).toBe("https://api.example.com");
  });
});
