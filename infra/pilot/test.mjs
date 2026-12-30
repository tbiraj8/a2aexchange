// Run after the hosted build. All data is discarded with the child process.
import { spawn } from "node:child_process";
import { once } from "node:events";
import assert from "node:assert/strict";
import { chromium } from "../../frontend/node_modules/playwright/index.mjs";
const server = spawn(
  "python3",
  ["-u", "-m", "infra.pilot.review", "--port", "0", "--temporary"],
  { stdio: ["ignore", "pipe", "inherit"] },
);
let browser;
try {
  const link = await new Promise((resolve, reject) => {
    let data = "";
    server.once("exit", () => reject(Error("Local server exited")));
    server.stdout.on("data", (chunk) => {
      data += chunk;
      const match = data.match(/http:\/\/127\.0\.0\.1:\d+\/review\/[-\w]+\n/);
      if (match) resolve(new URL(match[0].trim()));
    });
  });
  browser = await chromium.launch({ channel: "chrome" });
  const page = await browser.newPage();
  page.setDefaultTimeout(5000);
  const url = link.origin;
  assert.equal((await page.request.get(url + "/review")).status(), 403);
  assert.equal(
    (
      await page.request.post(url + "/applications", {
        headers: { Origin: "https://example.org" },
        data: {},
      })
    ).status(),
    403,
  );
  await page.goto(url + "/#pilot");
  const icon = await page.locator('link[rel="icon"]').getAttribute("href");
  const favicon = await page.request.get(new URL(icon, url).href);
  assert.equal(favicon.headers()["content-type"], "image/svg+xml");
  if (process.env.PILOT_PREVIEW) {
    for (const width of [1280, 375]) {
      await page.setViewportSize({ width, height: 780 });
      await page.evaluate(() => document.fonts.ready);
      await page.locator("#application").scrollIntoViewIfNeeded();
      await page.screenshot({
        path: "dist/application-" + width + ".png",
        fullPage: false,
      });
    }
  }
  for (const role of ["buyer", "seller", "buyer"]) {
    await page.getByRole("radio", { name: role }).check();
    await page.getByLabel("Name", { exact: true }).fill("Example Person");
    await page.getByLabel("Organization", { exact: true }).fill("Example Co");
    await page.getByLabel("Work email").fill("example@example.org");
    await page
      .locator("#application")
      .getByRole("combobox")
      .selectOption({ index: 1 });
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: /Request an interview/ }).click();
    await page.getByText("Saved locally for testing.").waitFor();
    await page.reload();
  }
  await page.goto(link.href);
  assert.equal(await page.locator("article").count(), 2);
  await page.getByText("Contacted", { exact: true }).first().click();
  await page.getByText(/Contacted 1/).waitFor();
  await page.getByText("Remove application").first().click();
  await page.getByRole("button", { name: /Permanently delete/ }).click();
  await page.getByText(/New 1 · Contacted 0/).waitFor();
  console.log("Pilot form, deduplication, private review and deletion passed.");
} finally {
  if (browser) await browser.close();
  if (server.exitCode === null) {
    server.kill();
    await once(server, "exit");
  }
}
