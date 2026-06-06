// §16.6, AC-13, AC-14, E2E-EXT-01…06, E2E-API-01, E2E-API-05 — Puppeteer E2E tests

import puppeteer, { Browser, Page } from "puppeteer";
import * as path from "path";

const EXTENSION_DIST = process.env.EXTENSION_DIST_PATH ?? "./extension/dist";
const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";
const EXTENSION_ID = process.env.EXTENSION_ID ?? "";

// Test pages: mix of news, wiki, social-embeds, React SPAs (AC-13, AC-14)
const TEST_PAGES = [
  "https://en.wikipedia.org/wiki/Inflation",
  "https://apnews.com",
  "https://reuters.com",
  "https://www.bbc.com/news",
  "https://techcrunch.com",
];

// A 3-sentence excerpt long enough to contain verifiable claims
const TEST_TEXT =
  "The United States unemployment rate fell to 3.7 percent in October 2023. " +
  "The Federal Reserve raised interest rates eleven times between 2022 and 2023. " +
  "Global CO2 concentrations exceeded 420 parts per million in 2023.";

let browser: Browser;

beforeAll(async () => {
  browser = await puppeteer.launch({
    headless: false, // extensions require headful mode in Puppeteer
    args: [
      `--disable-extensions-except=${path.resolve(EXTENSION_DIST)}`,
      `--load-extension=${path.resolve(EXTENSION_DIST)}`,
      "--no-sandbox",
    ],
  });
});

afterAll(async () => {
  await browser.close();
});

// ── E2E-EXT-01: sidebar iframe visible within 300 ms of mouseup ──────────
// Spec ref: AC-13, FR-5
test("E2E-EXT-01: sidebar injects within 300ms of mouseup", async () => {
  const page = await browser.newPage();
  await page.goto(TEST_PAGES[0], { waitUntil: "domcontentloaded" });

  await page.evaluate((text) => {
    const p = document.createElement("p");
    p.id = "claimtrace-test-target";
    p.textContent = text;
    document.body.prepend(p);
  }, TEST_TEXT);

  const injectionMs = await page.evaluate(async () => {
    const target = document.getElementById("claimtrace-test-target")!;
    const range = document.createRange();
    range.selectNodeContents(target);
    const sel = window.getSelection()!;
    sel.removeAllRanges();
    sel.addRange(range);

    const t0 = performance.now();
    target.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));

    for (let i = 0; i < 100; i++) {
      await new Promise((r) => setTimeout(r, 10));
      if (document.getElementById("claimtrace-sidebar-host")) {
        return performance.now() - t0;
      }
    }
    return -1;
  });

  expect(injectionMs).toBeGreaterThan(0);
  expect(injectionMs).toBeLessThan(300); // AC-13

  await page.close();
}, 15_000);


// ── E2E-EXT-02: at least one ClaimCard (or stub JSON) renders in sidebar ─
// Spec ref: §5.1 step 11
test("E2E-EXT-02: sidebar renders API result after verification", async () => {
  const page = await browser.newPage();
  await page.goto(TEST_PAGES[0], { waitUntil: "domcontentloaded" });

  await page.evaluate((text) => {
    const p = document.createElement("p");
    p.id = "claimtrace-test-target";
    p.textContent = text;
    document.body.prepend(p);
  }, TEST_TEXT);

  await page.evaluate(() => {
    const target = document.getElementById("claimtrace-test-target")!;
    const range = document.createRange();
    range.selectNodeContents(target);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    target.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  });

  await page.waitForSelector("#claimtrace-sidebar-host", { timeout: 2000 });

  const sidebarFrame = await page
    .waitForSelector("#claimtrace-sidebar-host iframe")
    .then((el) => el!.contentFrame());

  if (!sidebarFrame) throw new Error("Could not access sidebar iframe");

  await sidebarFrame.waitForFunction(
    () => {
      const pre = document.querySelector("pre");
      return pre !== null && pre.textContent!.includes("verdicts");
    },
    { timeout: 15_000 }
  );

  const hasVerdicts = await sidebarFrame.evaluate(() => {
    const pre = document.querySelector("pre");
    return pre?.textContent?.includes("verdicts") ?? false;
  });

  expect(hasVerdicts).toBe(true);
  await page.close();
}, 30_000);


// ── E2E-EXT-03: host layout unchanged after sidebar injection ────────────
// Spec ref: AC-14, FR-6
test("E2E-EXT-03: host page layout unchanged after sidebar injection", async () => {
  const page = await browser.newPage();
  await page.setViewport({ width: 1280, height: 900 });
  await page.goto("https://en.wikipedia.org/wiki/Inflation", {
    waitUntil: "domcontentloaded",
  });

  const layoutBefore = await page.evaluate(() => {
    const body = document.body;
    return {
      width: body.getBoundingClientRect().width,
      marginLeft: getComputedStyle(body).marginLeft,
      marginRight: getComputedStyle(body).marginRight,
      paddingLeft: getComputedStyle(body).paddingLeft,
      overflow: getComputedStyle(body).overflow,
    };
  });

  await page.evaluate((text) => {
    const p = document.createElement("p");
    p.id = "ct-test";
    p.textContent = text;
    document.body.prepend(p);
    const range = document.createRange();
    range.selectNodeContents(p);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    p.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  }, TEST_TEXT);

  await page.waitForSelector("#claimtrace-sidebar-host", { timeout: 2000 });

  const layoutAfter = await page.evaluate(() => {
    const body = document.body;
    return {
      width: body.getBoundingClientRect().width,
      marginLeft: getComputedStyle(body).marginLeft,
      marginRight: getComputedStyle(body).marginRight,
      paddingLeft: getComputedStyle(body).paddingLeft,
      overflow: getComputedStyle(body).overflow,
    };
  });

  // Host layout must be pixel-identical (AC-14)
  expect(layoutAfter.width).toBe(layoutBefore.width);
  expect(layoutAfter.marginLeft).toBe(layoutBefore.marginLeft);
  expect(layoutAfter.marginRight).toBe(layoutBefore.marginRight);
  expect(layoutAfter.paddingLeft).toBe(layoutBefore.paddingLeft);
  expect(layoutAfter.overflow).toBe(layoutBefore.overflow);

  await page.close();
}, 15_000);


// ── E2E-EXT-04: outside click closes sidebar ─────────────────────────────
// Spec ref: FR-8
test("E2E-EXT-04: clicking outside sidebar closes it", async () => {
  const page = await browser.newPage();
  await page.goto(TEST_PAGES[0], { waitUntil: "domcontentloaded" });

  await page.evaluate((text) => {
    const p = document.createElement("p");
    p.id = "ct-test";
    p.textContent = text;
    document.body.prepend(p);
    const range = document.createRange();
    range.selectNodeContents(p);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    p.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  }, TEST_TEXT);

  await page.waitForSelector("#claimtrace-sidebar-host", { timeout: 2000 });

  await page.mouse.click(50, 50);

  const sidebarPresent = await page.evaluate(
    () => !!document.getElementById("claimtrace-sidebar-host")
  );
  expect(sidebarPresent).toBe(false);

  await page.close();
}, 10_000);


// ── E2E-EXT-05: Escape key closes sidebar ───────────────────────────────
// Spec ref: FR-8
test("E2E-EXT-05: pressing Escape closes sidebar", async () => {
  const page = await browser.newPage();
  await page.goto(TEST_PAGES[0], { waitUntil: "domcontentloaded" });

  await page.evaluate((text) => {
    const p = document.createElement("p");
    p.id = "ct-test";
    p.textContent = text;
    document.body.prepend(p);
    const range = document.createRange();
    range.selectNodeContents(p);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    p.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  }, TEST_TEXT);

  await page.waitForSelector("#claimtrace-sidebar-host", { timeout: 2000 });

  await page.keyboard.press("Escape");

  const sidebarPresent = await page.evaluate(
    () => !!document.getElementById("claimtrace-sidebar-host")
  );
  expect(sidebarPresent).toBe(false);

  await page.close();
}, 10_000);


// ── E2E-EXT-06: selection < 20 chars → no sidebar, inline message shown ─
// Spec ref: FR-3, §5.2
test("E2E-EXT-06: short selection shows inline message, no sidebar", async () => {
  const page = await browser.newPage();
  await page.goto(TEST_PAGES[0], { waitUntil: "domcontentloaded" });

  await page.evaluate(() => {
    const p = document.createElement("p");
    p.id = "ct-short";
    p.textContent = "Too short"; // 9 chars — below 20 minimum
    document.body.prepend(p);
    const range = document.createRange();
    range.selectNodeContents(p);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    p.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  });

  await new Promise((r) => setTimeout(r, 300));

  const sidebarPresent = await page.evaluate(
    () => !!document.getElementById("claimtrace-sidebar-host")
  );
  const toastPresent = await page.evaluate(
    () => !!document.getElementById("claimtrace-toast")
  );

  expect(sidebarPresent).toBe(false); // no sidebar injection
  expect(toastPresent).toBe(true);    // inline message shown

  await page.close();
}, 10_000);


// ── E2E-API-01: POST /api/verify from extension returns 200 in < 7500 ms ─
// Spec ref: AC-1, §6.1, NFR-1
test("E2E-API-01: verify endpoint returns 200 with verdicts within 7500ms", async () => {
  const page: Page = await browser.newPage();
  await page.goto(TEST_PAGES[0], { waitUntil: "domcontentloaded" });

  let responseStatus: number | null = null;
  let responseTime: number | null = null;

  page.on("response", async (response) => {
    if (response.url().includes("/api/verify")) {
      responseStatus = response.status();
    }
  });

  const t0 = Date.now();

  await page.evaluate((text) => {
    const p = document.createElement("p");
    p.id = "ct-test";
    p.textContent = text;
    document.body.prepend(p);
    const range = document.createRange();
    range.selectNodeContents(p);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    p.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  }, TEST_TEXT);

  await page.waitForSelector("#claimtrace-sidebar-host", { timeout: 2000 });

  const sidebarFrame = await page
    .waitForSelector("#claimtrace-sidebar-host iframe")
    .then((el) => el!.contentFrame());

  if (!sidebarFrame) throw new Error("Sidebar frame not accessible");

  await sidebarFrame.waitForFunction(
    () => {
      const pre = document.querySelector("pre");
      const errMsg = document.querySelector("[style*='#f87171']");
      return (
        (pre !== null && pre.textContent!.length > 10) ||
        errMsg !== null
      );
    },
    { timeout: 15_000 }
  );

  responseTime = Date.now() - t0;

  expect(responseStatus).toBe(200);
  expect(responseTime).toBeLessThan(7500); // AC-1

  await page.close();
}, 30_000);


// ── E2E-API-05: /health endpoint returns 200 ────────────────────────────
// Spec ref: §6.2
test("E2E-API-05: /health returns 200", async () => {
  const page = await browser.newPage();
  const response = await page.goto(`${BACKEND_URL}/health`);
  expect(response?.status()).toBe(200);
  const body = await response?.json() as { status?: string };
  expect(body?.status).toBe("ok");
  await page.close();
}, 10_000);

// Suppress unused variable warning — EXTENSION_ID used for env docs
void EXTENSION_ID;
