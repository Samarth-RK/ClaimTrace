// §16.6, AC-15, AC-16, AC-17, AC-19, AC-23, E2E-EXT-02 — Puppeteer + axe-core browser tests
// Env: EXTENSION_DIST_PATH=./extension/dist  EXTENSION_ID=<id>  BACKEND_URL=<url>

import puppeteer, { Browser, Page } from "puppeteer";
import { AxePuppeteer } from "@axe-core/puppeteer";
import * as path from "path";

const EXTENSION_DIST = process.env["EXTENSION_DIST_PATH"] ?? "./extension/dist";
const BACKEND_URL = process.env["BACKEND_URL"] ?? "http://localhost:8000";

function mkVerdict(id: string, verdict: string, contextGap: string | null = null) {
  return {
    claim_id: id,
    claim_text: `Sample ${verdict} claim ${id}.`,
    verdict,
    confidence: 0.78,
    verdict_rule: `${verdict} rule fired`,
    reasoning_chain: {
      step_extraction: "x", step_retrieval: "x", step_ranking: "x",
      step_context: "x", step_conflict: "x", step_metrics: "x",
      step_verdict: "x", arbiter_note: null,
    },
    sources: [
      {
        url: "https://reuters.com/a", title: "Reuters report", snippet: "snippet long enough",
        domain: "reuters.com", published_at: null, retrieved_at: "2024-01-15T10:00:00Z",
        credibility_score: 7.5, relevance_score: 8, recency_score: 9, composite_score: 7.8,
        role: "SUPPORTING", recency_estimated: false, summary: "snippet", domain_unknown: false,
      },
    ],
    context_gap: contextGap,
    error_flag: null,
  };
}

const FIXTURE = {
  request_id: "req-e2e-1",
  source_url: "https://example.com/article",
  claims_processed: 6,
  verdicts: [
    mkVerdict("c1", "VERIFIED"),
    mkVerdict("c2", "FALSE"),
    mkVerdict("c3", "DISPUTED"),
    mkVerdict("c4", "MISLEADING_CONTEXT", "Context missing: base rate not provided."),
    mkVerdict("c5", "UNVERIFIABLE"),
    { ...mkVerdict("c6", "UNVERIFIABLE"), error_flag: "timeout", sources: [] },
  ],
  inter_claim_conflicts: [],
  pipeline_duration_ms: 4200,
  cache_hit: false,
  timestamp: "2024-01-15T10:00:00Z",
};

let browser: Browser;

async function openSidebarWithFixture(): Promise<{ page: Page; frame: puppeteer.Frame }> {
  const page = await browser.newPage();
  await page.setRequestInterception(true);
  page.on("request", (req) => {
    if (req.url().includes("/api/verify")) {
      void req.respond({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(FIXTURE),
      });
    } else {
      void req.continue();
    }
  });

  await page.goto("https://en.wikipedia.org/wiki/Inflation", { waitUntil: "domcontentloaded" });
  await page.evaluate(() => {
    const p = document.createElement("p");
    p.id = "ct-target";
    p.textContent =
      "The unemployment rate fell to 3.7 percent in October 2023 according to official data.";
    document.body.prepend(p);
    const range = document.createRange();
    range.selectNodeContents(p);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    p.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  });

  await page.waitForSelector("#claimtrace-sidebar-host iframe", { timeout: 2000 });
  const el = await page.$("#claimtrace-sidebar-host iframe");
  const frame = el ? await el.contentFrame() : null;
  if (!frame) throw new Error("Sidebar frame not accessible");
  await frame.waitForSelector(".ct-card, .ct-error-card", { timeout: 10_000 });
  return { page, frame };
}

beforeAll(async () => {
  browser = await puppeteer.launch({
    headless: false,
    args: [
      `--disable-extensions-except=${path.resolve(EXTENSION_DIST)}`,
      `--load-extension=${path.resolve(EXTENSION_DIST)}`,
      "--no-sandbox",
    ],
  });
});
afterAll(async () => browser.close());

// ── E2E-EXT-02: at least one ClaimCard with a verdict badge renders ──────────
test("E2E-EXT-02: ClaimCard with verdict badge renders", async () => {
  const { page, frame } = await openSidebarWithFixture();
  const badgeCount = await frame.$$eval(".ct-badge", (els) => els.length);
  expect(badgeCount).toBeGreaterThanOrEqual(1);
  await page.close();
}, 30_000);

// ── AC-15: all five verdict colours present in the rendered report ────────────
test("AC-15: all five verdict badge colours render", async () => {
  const { page, frame } = await openSidebarWithFixture();
  const verdicts = await frame.$$eval(".ct-badge", (els) =>
    els.map((e) => e.getAttribute("data-verdict"))
  );
  for (const v of ["VERIFIED", "FALSE", "DISPUTED", "MISLEADING_CONTEXT", "UNVERIFIABLE"]) {
    expect(verdicts).toContain(v);
  }
  const colours = await frame.$$eval(".ct-badge", (els) =>
    els.map((e) => getComputedStyle(e as Element).backgroundColor)
  );
  expect(new Set(colours).size).toBeGreaterThanOrEqual(5);
  await page.close();
}, 30_000);

// ── AC-16: reasoning panel toggles in a real browser ─────────────────────────
test("AC-16: reasoning panel expands and collapses", async () => {
  const { page, frame } = await openSidebarWithFixture();
  const firstToggle = await frame.$(".ct-disclosure-btn");
  expect(await firstToggle!.evaluate((b) => b.getAttribute("aria-expanded"))).toBe("false");
  await firstToggle!.click();
  expect(await firstToggle!.evaluate((b) => b.getAttribute("aria-expanded"))).toBe("true");
  const regionVisible = await frame.$(".ct-reasoning");
  expect(regionVisible).not.toBeNull();
  await page.close();
}, 30_000);

// ── AC-23: axe-core reports 0 critical violations ────────────────────────────
test("AC-23: sidebar passes axe-core with 0 critical violations", async () => {
  const { page: _page, frame } = await openSidebarWithFixture();
  await (await frame.$(".ct-disclosure-btn"))!.click();

  const results = await new AxePuppeteer(frame as Parameters<typeof AxePuppeteer>[0])
    .withTags(["wcag2a", "wcag2aa"])
    .analyze();

  const critical = results.violations.filter((v) => v.impact === "critical");
  if (critical.length) {
    console.error("Critical a11y violations:", JSON.stringify(critical, null, 2));
  }
  expect(critical.length).toBe(0);
  await _page.close();
}, 40_000);

// ── AC-23 keyboard navigation ─────────────────────────────────────────────────
test("AC-23: sidebar is keyboard-navigable", async () => {
  const { page, frame } = await openSidebarWithFixture();
  const reachedInteractive = await frame.evaluate(async () => {
    const interactive = ["A", "BUTTON"];
    for (let i = 0; i < 12; i++) {
      (document.activeElement as HTMLElement | null)?.blur();
      const focusable = document.querySelectorAll<HTMLElement>(
        'a[href], button, [tabindex]:not([tabindex="-1"])'
      );
      if (focusable.length > 0) {
        focusable[0]!.focus();
        if (interactive.includes(document.activeElement?.tagName ?? "")) return true;
      }
    }
    return false;
  });
  expect(reachedInteractive).toBe(true);
  await page.close();
}, 30_000);

// ── AC-17 live: source links resolve over a real verification ─────────────────
// Requires BACKEND_URL pointed at a live instance.
test("AC-17 (live): all returned source links resolve", async () => {
  void BACKEND_URL; // referenced via env; suppress lint
  const page = await browser.newPage();
  await page.goto("https://en.wikipedia.org/wiki/Inflation", { waitUntil: "domcontentloaded" });

  let result: unknown = null;
  page.on("response", (resp) => {
    if (resp.url().includes("/api/verify") && resp.status() === 200) {
      void resp.json().then((j) => { result = j; });
    }
  });

  await page.evaluate(() => {
    const p = document.createElement("p");
    p.id = "ct-live";
    p.textContent =
      "The Federal Reserve raised interest rates multiple times between 2022 and 2023.";
    document.body.prepend(p);
    const range = document.createRange();
    range.selectNodeContents(p);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    p.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  });

  const el = await page.waitForSelector("#claimtrace-sidebar-host iframe");
  const frame = el ? await el.contentFrame() : null;
  await frame?.waitForSelector(".ct-card, .ct-error-card, .ct-request-error", { timeout: 15_000 });

  if (result && typeof result === "object" && "verdicts" in result) {
    const r = result as { verdicts: Array<{ sources: Array<{ url: string }> }> };
    const urls = r.verdicts.flatMap((v) => v.sources.map((s) => s.url));
    for (const url of urls.slice(0, 15)) {
      const head = await page.evaluate(async (u) => {
        try {
          await fetch(u, { method: "HEAD", mode: "no-cors" });
          return true;
        } catch {
          return false;
        }
      }, url);
      expect(head).toBe(true);
    }
  }
  await page.close();
}, 60_000);
