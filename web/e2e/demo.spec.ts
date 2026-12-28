import { AxeBuilder } from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { readFile } from "node:fs/promises";

async function settled(page: Page) {
  // A first start reads 400 emails before the cards are complete.
  await expect(page.getByRole("heading", { level: 1 })).toContainText("3 changes need your attention.", { timeout: 90_000 });
}

test.beforeEach(async ({ page }) => {
  test.setTimeout(120_000);
  page.on("pageerror", (error) => { throw error; });
  // Nothing on the page may load anything from outside this computer.
  page.on("request", (request) => expect(new URL(request.url()).hostname).toMatch(/^(127\.0\.0\.1|localhost)$|^$/));
  await page.goto("/");
  await settled(page);
});

test("every screen meets WCAG AA in light and dark, on a computer and a phone", async ({ page }) => {
  for (const colorScheme of ["light", "dark"] as const) {
    for (const width of [1200, 390]) {
      await page.emulateMedia({ colorScheme });
      await page.setViewportSize({ width, height: 800 });
      await page.goto("/#/");
      await settled(page);
      const card = await page.getByRole("list", { name: "Needs your attention" }).getByRole("link").first().getAttribute("href");
      for (const path of ["#/", card!, "#/plans", "#/ask", "#/settings"]) {
        await page.goto(`/${path}`);
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
        await expect(page.getByText("Loading", { exact: true })).toHaveCount(0);
        const found = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
        expect(found.violations.map((v) => `${path} ${colorScheme} ${width}: ${v.id} ${v.nodes[0]?.html}`)).toEqual([]);
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(overflow, `${path} is wider than a ${width}px screen`).toBeLessThanOrEqual(0);
      }
    }
  }
});

test("the demo story", async ({ page }) => {
  // 1. What needs attention, and what it all costs.
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Your subscriptions cost 6,840 AED a year.");
  const attention = page.getByRole("list", { name: "Needs your attention" });
  const top = attention.getByRole("listitem").first();
  await expect(top).toContainText("Halyra");
  await expect(top).toContainText("+30 AED/month from 1 March 2027");
  await expect(top).toContainText("9 days left");

  // 2. Every figure points at its sentence in the original email.
  await top.getByRole("link").first().click();
  await page.getByRole("button", { name: "229 AED", exact: true }).first().hover();
  const lit = page.locator("mark.on");
  await expect(lit.first()).toBeVisible();
  expect((await lit.allTextContents()).join("")).toContain("229 AED");

  // 3. The two changes that matter. The re-worded paragraph is folded away.
  const terms = page.getByRole("region", { name: "What changed in the terms" });
  await expect(terms.getByRole("article")).toHaveCount(2);
  await expect(terms).toContainText("early termination fee equal to one month's price");
  await expect(terms).toContainText("60");
  await expect(terms.getByText(/reworded with the same meaning/)).toBeVisible();

  // 4. Nothing happens until it is approved, one suggestion at a time.
  const reminder = page.getByRole("region", { name: "Calendar reminder" });
  await expect(reminder).toContainText("25 February 2027");
  const download = page.waitForEvent("download");
  await reminder.getByRole("button", { name: /^Approve/ }).click();
  const calendar = await readFile(await (await download).path(), "utf-8");
  expect(calendar).toContain("BEGIN:VEVENT");
  expect(calendar).toContain("20270225");
  const draft = page.getByRole("region", { name: /keep your current price/i });
  await expect(draft.getByRole("button", { name: /^Approve/ })).toBeVisible();
  await draft.getByRole("button", { name: /^Approve/ }).click();
  await expect(draft).toContainText(/draft/i);
  await expect(draft).toContainText(/not been sent|Nothing has been sent/i);

  // 5. The email that talks to the AI is flagged, and its real price change is still reported.
  await page.goto("/#/");
  await page.getByRole("listitem").filter({ hasText: "Plumvue" }).filter({ hasText: "days left" }).getByRole("link").first().click();
  await expect(page.getByRole("heading", { name: "Suspicious text in this email" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("+6 AED/month");

  // 6. A question gets an answer that quotes its source.
  await page.goto("/#/ask");
  await page.getByLabel("Your question").fill("What's my gym's cancellation fee?");
  await page.keyboard.press("Enter");
  await expect(page.locator(".answer")).toContainText("150 AED");
  await page.getByRole("button", { name: /Ironfern Gym/ }).first().click();
  await expect(page.getByRole("dialog").locator("mark").filter({ hasText: "150 AED" })).toBeVisible();
});

test("the whole story works with the keyboard alone", async ({ page }) => {
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: /skip/i })).toBeFocused();
  const card = page.getByRole("list", { name: "Needs your attention" }).getByRole("listitem").nth(2);
  await card.getByRole("link").first().focus();
  await page.keyboard.press("Enter");
  const suggestion = page.getByRole("region", { name: "Calendar reminder" });
  await suggestion.getByRole("button", { name: /^Reject/ }).focus();
  await page.keyboard.press("Enter");
  await expect(suggestion).toContainText(/Rejected/);
});
