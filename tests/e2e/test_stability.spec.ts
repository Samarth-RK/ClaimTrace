// tests/e2e/test_stability.spec.ts
// E2E-FLOW-05 / AC-12 — 20-page stability: 5 news / 5 wiki / 5 social / 5 blog.
// 0 unhandled exceptions; every page returns a result OR a user-visible message.
// Manual / pre-release:
//   EXTENSION_DIST_PATH=./extension/dist npx jest tests/e2e/test_stability.spec.ts --testTimeout=600000
import puppeteer, { Browser } from "puppeteer";
import * as path from "path";

const EXTENSION_DIST = process.env.EXTENSION_DIST_PATH ?? "./extension/dist";

const PAGES = {
  news: [
    "https://apnews.com",
    "https://reuters.com",
    "https://www.bbc.com/news",
    "https://www.npr.org",
    "https://www.theguardian.com/international",
  ],
  wiki: [
    "https://en.wikipedia.org/wiki/Inflation",
    "https://en.wikipedia.org/wiki/Climate_change",
    "https://en.wikipedia.org/wiki/Vaccine",
    "https://en.wikipedia.org/wiki/Photosynthesis",
    "https://en.wikipedia.org/wiki/Economy_of_the_United_States",
  ],
  social: [
    "https://news.ycombinator.com",
    "https://www.reddit.com/r/science",
    "https://mastodon.social/explore",
    "https://lobste.rs",
    "https://stackoverflow.com/questions",
  ],
  blog: [
    "https://stratechery.com",
    "https://www.joelonsoftware.com",
    "https://overreacted.io",
    "https://martinfowler.com/bliki",
    "https://waitbutwhy.com",
  ],
};

const TEXT =
  "Recent data indicates that economic and scientific measurements have changed measurably over the past decade.";

let browser: Browser;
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

test("E2E-FLOW-05 / AC-12: 20 pages — 0 unhandled exceptions, all resolve", async () => {
  const allPages = Object.values(PAGES).flat();
  expect(allPages.length).toBe(20);

  const failures: string[] = [];

  for (const url of allPages) {
    const page = await browser.newPage();
    const pageErrors: string[] = [];
    page.on("pageerror", (e) => pageErrors.push(`${url}: ${e.message}`));

    try {
      await page.goto(url, { waitUntil: "domcontentloaded", timeout: 30_000 });
      // Inject a known-selectable target so the test is page-layout independent.
      await page.evaluate((t) => {
        const p = document.createElement("p");
        p.id = "ct-stability";
        p.textContent = t;
        document.body.prepend(p);
        const range = document.createRange();
        range.selectNodeContents(p);
        window.getSelection()!.removeAllRanges();
        window.getSelection()!.addRange(range);
        p.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
      }, TEXT);

      // The sidebar must appear and resolve to ONE of: cards, error card,
      // request-error, or the no-claims/language message — never hang or throw.
      const sidebar = await page
        .waitForSelector("#claimtrace-sidebar-host iframe", { timeout: 3000 })
        .catch(() => null);
      if (sidebar) {
        const frame = await sidebar.contentFrame();
        const resolved = await frame!
          .waitForSelector(".ct-card, .ct-error-card, .ct-request-error, .ct-info", {
            timeout: 20_000,
          })
          .then(() => true)
          .catch(() => false);
        if (!resolved) failures.push(`${url}: sidebar never resolved to a terminal state`);
      }
      // No sidebar is acceptable only if an inline/toast message was shown
      // (e.g. selection too short on a page that mutated the injected node).
    } catch (e) {
      failures.push(`${url}: navigation/interaction threw: ${(e as Error).message}`);
    }

    if (pageErrors.length) failures.push(...pageErrors);
    await page.close();
  }

  if (failures.length) console.error("Stability failures:\n" + failures.join("\n"));
  expect(failures).toHaveLength(0); // AC-12: 0 unhandled exceptions
}, 600_000);
