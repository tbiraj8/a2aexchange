import { chromium } from "playwright";
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

const url = `http://127.0.0.1:${process.env.EXCHANGE_PORT || 5180}`;
const workspace = "dev" + randomUUID().slice(0, 8);
const owner = execFileSync(
  "docker",
  [
    "compose",
    "-p",
    process.env.COMPOSE_PROJECT_NAME,
    "-f",
    "compose.sandbox.yaml",
    "exec",
    "-T",
    "gateway",
    "python",
    "-m",
    "backend.registry",
    workspace,
  ],
  { encoding: "utf8" },
).trim();
const browser = await chromium.launch({ channel: "chrome" });
const folder = await mkdtemp(join(tmpdir(), "exchange-starters-"));
try {
  const page = await browser.newPage({
    viewport: { width: 1280, height: 900 },
  });
  page.setDefaultTimeout(12000);
  const button = (name) => page.getByRole("button", { name, exact: true });
  const field = (name) => page.getByLabel(name, { exact: true });
  async function issuedKey(role) {
    await button("Reveal key").click();
    const key = await field(role + " key").inputValue();
    assert.ok(/^[\w-]{40,}$/.test(key));
    await button("Dismiss key").click();
    return key;
  }
  async function download(locator, filename) {
    const ready = page.waitForEvent("download");
    await locator.click();
    const file = await ready;
    const path = join(folder, filename);
    await file.saveAs(path);
    return path;
  }
  await page.goto(url);
  await page.getByLabel("Workspace role").selectOption("Owner");
  await field("Owner key").fill(owner);
  await button("Connect").click();
  await button("Register buyer").click();
  const buyer = await issuedKey("Buyer");
  for (const [name, filename, runtime] of [
    ["Python", "seller.py", "python3"],
    ["TypeScript", "seller.ts", process.execPath],
  ]) {
    await field("Seller name").fill(name);
    await button("Register seller").click();
    const token = await issuedKey("Seller");
    const account = workspace + ":" + name;
    await page
      .getByText("export AGENT_ID='" + account + "'", { exact: false })
      .waitFor();
    const script = await download(
      page.getByRole("link", { name: "Download " + name }),
      filename,
    );
    // Run only the exact repository source in this disposable workspace.
    assert.deepEqual(
      await readFile(script),
      await readFile("backend/starters/" + filename),
    );
    const child = spawn(runtime, [script], {
      cwd: folder,
      env: {
        PATH: process.env.PATH,
        EXCHANGE_URL: url + "/api",
        AGENT_ID: account,
        TOKEN: token,
      },
      stdio: ["ignore", "ignore", "inherit"],
    });
    try {
      await page.getByText("Online", { exact: true }).waitFor();
      await button("Run conformance test").click();
      await page.getByText("Trade verified", { exact: true }).waitFor();
      const receiptFile = await download(
        button("Download receipt JSON"),
        "receipt.json",
      );
      const receipt = JSON.parse(await readFile(receiptFile, "utf8"));
      assert.equal(receipt.seller, account);
      assert.equal(receipt.state, "PAID");
      assert.equal(receipt.price, 7);
      assert.equal(receipt.transfers.length, 2);
      const response = await fetch(
        url + "/api/jobs/" + receipt.id + "/receipt",
        {
          headers: { Authorization: "Bearer " + buyer },
        },
      );
      assert.deepEqual(receipt, await response.json());
      if (process.env.PORTAL_SCREENSHOT)
        await page.screenshot({
          path: process.env.PORTAL_SCREENSHOT,
          fullPage: true,
        });
      await page.setViewportSize({ width: 375, height: 810 });
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      await page.setViewportSize({ width: 1280, height: 900 });
    } finally {
      child.kill();
    }
    await button("Pause seller").click();
    await button("Resume seller").click();
    await button("Rotate key").click();
    await button("Confirm rotation").click();
    const rotated = await issuedKey("Seller");
    assert.ok(rotated !== token);
    await button("Revoke key").click();
    await button("Confirm revocation").click();
    await page.getByText("Revoked", { exact: true }).waitFor();
    for (const key of [token, rotated]) {
      const status = await fetch(url + "/api/seller/workspace", {
        headers: { Authorization: "Bearer " + key },
      });
      assert.equal(status.status, 401);
    }
  }
  const wallet = await fetch(url + "/api/workspace", {
    headers: { Authorization: "Bearer " + buyer, "A2A-Version": "1.0" },
  });
  const { credits, held } = await wallet.json();
  assert.deepEqual([credits, held], [86, 0]);
  console.log(
    "Developer Portal verified both downloaded sellers, two receipts, key lifecycle and 86 available / 0 held.",
  );
} finally {
  await browser.close();
  await rm(folder, { recursive: true, force: true });
}
