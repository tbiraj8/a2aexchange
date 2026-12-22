import { chromium } from "playwright";
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
const url = process.env.DEMO_URL || "http://127.0.0.1:5173";
const dir = "../evidence";
await mkdir(dir, { recursive: true });
const browser = await chromium.launch({ channel: "chrome" });
const errors = [];
try {
  for (const [scenario, outcome] of [
    ["Correct delivery", "Paid"],
    ["Wrong total", "Refunded"],
  ]) {
    const size = { width: 1440, height: 1040 };
    const context = await browser.newContext({
      viewport: size,
      recordVideo: { dir, size },
    });
    const page = await context.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    const video = page.video();
    await page.goto(url);
    await page.getByText("Connected").waitFor();
    await page.getByLabel(scenario).check();
    await page.waitForTimeout(1400);
    await page.getByRole("button", { name: "Post job" }).click();
    await page.locator(".market .OPEN").waitFor();
    await page.locator(".market .RESERVED").waitFor();
    assert.match(await page.locator(".winner").innerText(), /Accepted 7/);
    await page.screenshot({ path: "../evidence/marketplace.png" });
    await page
      .locator(".market")
      .getByText(outcome, { exact: true })
      .waitFor({ timeout: 35000 });
    assert.equal(await page.locator(".row").count(), 3);
    assert.equal(
      await page
        .locator(".row")
        .getByText(/Expected/)
        .count(),
      outcome === "Paid" ? 0 : 1,
    );
    await page.waitForTimeout(2500);
    await page.getByRole("button", { name: "Ledger" }).click();
    assert.match(
      await page.locator(".list button").first().innerText(),
      outcome === "Paid" ? /Reserve → Standard/ : /Reserve → Buyer/,
    );
    await page.waitForTimeout(1800);
    await page.getByRole("button", { name: "Job history" }).click();
    await page.locator(".list button").first().click();
    await page.waitForTimeout(800);
    await context.close();
    await video.saveAs(dir + "/" + outcome + ".webm");
    await video.delete();
    console.log(outcome, "verified");
  }
  const page = await browser.newPage({ viewport: { width: 375, height: 812 } });
  await page.goto(url);
  await page.getByText("Connected").waitFor();
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.screenshot({ path: "../evidence/mobile.png", fullPage: true });
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
