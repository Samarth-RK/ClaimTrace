// tests/e2e/test_flows.spec.ts
// §16.6 E2E-FLOW-01…04 — verdict-type flows against staging (real LLM + Serper).
// Manual / pre-release: requires a built extension/dist and a reachable backend.
//   EXTENSION_DIST_PATH=./extension/dist npx jest tests/e2e/test_flows.spec.ts --testTimeout=60000
import puppeteer, { Browser } from "puppeteer";
import * as path from "path";

const EXTENSION_DIST = process.env.EXTENSION_DIST_PATH ?? "./extension/dist";
let browser: Browser;

async function verifyText(text: string) {
  const page = await browser.newPage();
  let posted = false;
  let result: any = null;
  page.on("request", (r) => {
    if (r.url().includes("/api/verify")) posted = true;
  });
  page.on("response", async (r) => {
    if (r.url().includes("/api/verify") && r.status() === 200) result = await r.json();
  });
  await page.goto("https://en.wikipedia.org/wiki/Inflation", { waitUntil: "domcontentloaded" });
  await page.evaluate((t) => {
    const p = document.createElement("p");
    p.id = "ct";
    p.textContent = t;
    document.body.prepend(p);
    const range = document.createRange();
    range.selectNodeContents(p);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    p.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  }, text);
  const frame = await page
    .waitForSelector("#claimtrace-sidebar-host iframe")
    .then((e) => e!.contentFrame());
  // Wait for either cards, an error, or the language/no-claims message.
  await frame!.waitForSelector(".ct-card, .ct-error-card, .ct-request-error, .ct-info", {
    timeout: 15_000,
  });
  const bodyText = await frame!.$eval(".ct-body", (el) => el.textContent ?? "");
  return { page, posted, result, bodyText, frame };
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

// E2E-FLOW-01: a well-established true claim → VERIFIED, confidence ≥ 0.6
test("E2E-FLOW-01: known-true claim → VERIFIED conf ≥ 0.6", async () => {
  const { page, result } = await verifyText(
    "Water is composed of hydrogen and oxygen, with the chemical formula H2O."
  );
  const v = result?.verdicts?.[0];
  expect(v?.verdict).toBe("VERIFIED");
  expect(v?.confidence).toBeGreaterThanOrEqual(0.6);
  await page.close();
}, 40_000);

// E2E-FLOW-02: a well-established false claim → FALSE
test("E2E-FLOW-02: known-false claim → FALSE", async () => {
  const { page, result } = await verifyText(
    "The Great Wall of China is the only man-made structure visible from the Moon with the naked eye."
  );
  expect(result?.verdicts?.[0]?.verdict).toBe("FALSE");
  await page.close();
}, 40_000);

// E2E-FLOW-03: technically-true but cherry-picked → MISLEADING_CONTEXT
test("E2E-FLOW-03: base-rate omission → MISLEADING_CONTEXT", async () => {
  const { page, result } = await verifyText(
    "Violent crime rose 100 percent in the town last year, from one incident to two incidents."
  );
  // Accept MISLEADING_CONTEXT as the target; tolerate DISPUTED if sources conflict.
  expect(["MISLEADING_CONTEXT", "DISPUTED"]).toContain(result?.verdicts?.[0]?.verdict);
  await page.close();
}, 40_000);

// E2E-FLOW-04: non-English → user-visible message; no successful verdict
test("E2E-FLOW-04: non-English shows the English-only message", async () => {
  const { page, bodyText, result } = await verifyText(
    "El desempleo en el pais cayo al tres por ciento durante el mes pasado segun datos."
  );
  // Server short-circuits before the LLM pipeline (AC-19); the sidebar shows the
  // English-only message and renders no verdict cards.
  expect(bodyText).toMatch(/supports English text only/i);
  expect(result == null || (result.verdicts ?? []).length === 0).toBe(true);
  await page.close();
}, 40_000);
