// Serve only the hosted build via Playwright routing. No live AWS calls.
import { chromium } from "../frontend/node_modules/playwright/index.mjs";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
const policy = readFileSync(
  new URL("site.yaml", import.meta.url),
  "utf8",
).match(/ContentSecurityPolicy: "([^"]+)"/)[1];
const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (
      url.origin !== "https://a2aexchange.net" ||
      !(url.pathname === "/" || url.pathname.startsWith("/assets/"))
    ) {
      errors.push(url.pathname);
      return route.abort();
    }
    const file = url.pathname === "/" ? "index.html" : url.pathname.slice(1);
    return route.fulfill({
      path: new URL("../frontend/dist-hosted/" + file, import.meta.url)
        .pathname,
      headers: {
        "Content-Security-Policy": policy,
        "X-Content-Type-Options": "nosniff",
      },
    });
  });
  await page.clock.install();
  await page.goto("https://a2aexchange.net/");
  await page.getByText("Browser demo").waitFor({ timeout: 5000 });
  const post = page.getByRole("button", { name: "Post job" });
  for (const [scenario, status, balance] of [
    ["Correct delivery", "PAID", 93],
    ["Wrong total", "REFUNDED", 93],
    ["Expired delivery", "REFUNDED", 93],
  ]) {
    await page.getByLabel(scenario).check();
    await post.click();
    await page.clock.fastForward(2000);
    await page.locator(".RESERVED").waitFor({ timeout: 3000 });
    await page.clock.fastForward(32000);
    await page.locator("." + status).waitFor({ timeout: 3000 });
    assert.equal(
      await page.locator(".cash strong").innerText(),
      balance + " cr",
    );
  }
  await page.getByRole("spinbutton").first().fill("7");
  await post.click();
  await page.clock.fastForward(2000);
  await page.locator(".UNMATCHED").waitFor({ timeout: 3000 });
  await page.getByRole("button", { name: "Ledger" }).click();
  assert.equal(await page.locator(".list button").count(), 6);
  await page.reload();
  await page.getByText("100 cr").first().waitFor({ timeout: 3000 });
  assert.deepEqual(errors, []);
  console.log(
    "Hosted browser demo passed payment, refund, expiry, no match, ledger and reset",
  );
} finally {
  await browser.close();
}
