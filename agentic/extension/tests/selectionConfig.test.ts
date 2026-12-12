// Selection rules (20..2000 chars) and backend URL resolution (DESIGN §17.1).
import { describe, expect, it } from "vitest";
import { checkSelection, normalizeSelection, pageUrl } from "../src/selection";
import { API_BASE, FALLBACK_API_BASE, getApiBase, normalizeApiBase } from "../src/config";

describe("selection", () => {
  it("normalises whitespace and markup", () => {
    expect(normalizeSelection("  a <b>bold</b>\n\n claim\t ")).toBe("a bold claim");
  });
  it("enforces 20..2000 characters", () => {
    expect(checkSelection("   ")).toMatchObject({ ok: false, reason: "empty" });
    expect(checkSelection("too short")).toMatchObject({ ok: false, reason: "too_short" });
    expect(checkSelection("x".repeat(20))).toEqual({ ok: true, text: "x".repeat(20) });
    expect(checkSelection("x".repeat(2000)).ok).toBe(true);
    expect(checkSelection("x".repeat(2001))).toMatchObject({ ok: false, reason: "too_long" });
  });
  it("source url drops the query and fragment (AUDIT-SEC-L-4)", () => {
    expect(pageUrl("https://a.example/x?y=1#frag")).toBe("https://a.example/x");
  });
});

describe("backend URL", () => {
  it("defaults to localhost:8000", () => {
    expect(FALLBACK_API_BASE).toBe("http://localhost:8000");
    expect(API_BASE).toBe("http://localhost:8000");
  });
  it("normalises and validates", () => {
    expect(normalizeApiBase("https://api.example.com/")).toBe("https://api.example.com");
    expect(normalizeApiBase("https://api.example.com/claimtrace//")).toBe("https://api.example.com/claimtrace");
    expect(normalizeApiBase("ftp://x")).toBeNull();
    expect(normalizeApiBase("javascript:alert(1)")).toBeNull();
    expect(normalizeApiBase("https://user:pw@x.example")).toBeNull();
    expect(normalizeApiBase("not a url")).toBeNull();
  });
  it("prefers a valid stored override, ignores invalid ones", async () => {
    const store = (v: unknown) => ({ get: async () => ({ apiBase: v }) });
    expect(await getApiBase(store("https://prod.example.com/"))).toBe("https://prod.example.com");
    expect(await getApiBase(store("garbage"))).toBe(API_BASE);
    expect(await getApiBase(null)).toBe(API_BASE);
    expect(await getApiBase({ get: async () => Promise.reject(new Error("x")) })).toBe(API_BASE);
  });
});
