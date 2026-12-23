import { chromium } from "playwright";
import { execFileSync, spawn } from "node:child_process";
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { join, dirname } from "node:path";
import { once } from "node:events";
const timeout = setTimeout(() => {
  throw new Error("Gateway smoke test timed out");
}, 45000);
const url = `http://127.0.0.1:${process.env.EXCHANGE_PORT || 5180}`;
const card = await fetch(url + "/api/.well-known/agent-card.json");
assert.equal(card.status, 200);
assert.equal((await card.json()).supportedInterfaces[0].url, url + "/api");
assert.equal((await fetch(url + "/api/workspace")).status, 401);
for (const path of [
  "/api/missing",
  "/tests/fixtures/answers.json",
  "/backend/main.py",
]) {
  assert.equal((await fetch(url + path)).status, 404);
}
const name = "trial" + randomUUID().slice(0, 8);
const owner = execFileSync(
  "docker",
  [
    "compose",
    "-p",
    process.env.COMPOSE_PROJECT_NAME || "a2a-pr23-check",
    "-f",
    process.env.EXCHANGE_COMPOSE || "compose.sandbox.yaml",
    "exec",
    "-T",
    "gateway",
    "python",
    "-m",
    "backend.registry",
    name,
  ],
  { encoding: "utf8" },
).trim();
async function register(role, agent) {
  const response = await fetch(url + "/api/registry", {
    method: "POST",
    headers: {
      Authorization: "Bearer " + owner,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ name: agent, role }),
  });
  assert.equal(response.status, 201);
  return response.json();
}
const buyer = await register("buyer", "buyer");
const seller = await register("seller", "North");
const sellerScript = process.env.EXCHANGE_COMPOSE
  ? join(dirname(process.env.EXCHANGE_COMPOSE), "seller.mjs")
  : "agents/seller.mjs";
function start(restart) {
  return spawn(process.execPath, [sellerScript], {
    env: {
      EXCHANGE_URL: url + "/api",
      TOKEN: seller.token,
      AGENT_ID: seller.account,
      EXIT_AFTER_ACK: restart ? "0" : "1",
      CHECK_REPLAY: "1",
    },
    stdio: ["ignore", "pipe", "inherit"],
  });
}
const browser = await chromium.launch({ channel: "chrome" });
let child = start(false);
try {
  const page = await browser.newPage({
    viewport: { width: 1240, height: 850 },
  });
  page.setDefaultTimeout(10000);
  await page.goto(url);
  await page.getByLabel("Buyer key").fill(buyer.token);
  await page.getByRole("button", { name: "Connect" }).click();
  await page.getByText("North", { exact: true }).waitFor();
  const exit = once(child, "exit");
  await page.getByRole("button", { name: "Post job" }).click();
  await page.getByText("RESERVED", { exact: true }).first().waitFor();
  assert.equal((await exit)[0], 0);
  child = start(true);
  const replay = once(child.stdout, "data");
  await page.getByText("PAID", { exact: true }).first().waitFor();
  assert.match(String((await replay)[0]), /PAID 2/);
  await page.getByText(/Maple Wire/).waitFor();
  assert.match(await page.locator(".cash").innerText(), /93 cr.*0 cr/s);
  if (process.env.GATEWAY_SCREENSHOT)
    await page.screenshot({ path: "evidence/gateway.png", fullPage: true });
  const stopped = once(child, "exit");
  child.kill();
  await stopped;
  await page.getByRole("button", { name: /Replay as new job/ }).click();
  await page.getByRole("button", { name: "Cancel job" }).click();
  await page.getByText("CANCELED", { exact: true }).first().waitFor();
  await page.getByLabel("Filter by outcome").selectOption("CANCELED");
  assert.equal(await page.locator("button.item").count(), 1);
  assert.match(await page.locator(".cash").innerText(), /93 cr.*0 cr/s);
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.getByRole("button", { name: "Disconnect" }).click();
  await page.getByLabel("Buyer key").waitFor();
  await page.getByLabel("Workspace role").selectOption("Seller");
  await page.getByLabel("Seller key").fill(seller.token);
  await page.getByRole("button", { name: "Connect" }).click();
  await page.getByText("All fields verified").waitFor();
  assert.equal(await page.locator(".cash strong").innerText(), "7 cr");
  assert.equal(await page.getByText(/Maple Wire/).count(), 0);
  assert.equal(await page.locator(".receipt-row").count(), 1);
  if (process.env.GATEWAY_SCREENSHOT) {
    await page.setViewportSize({ width: 1120, height: 650 });
    await page.screenshot({ path: "evidence/seller.png", fullPage: true });
  }
  console.log(
    "Buyer posted from React. Independent seller restarted after ACK, delivered twice, settled once. Buyer 93, reserve 0.",
  );
} finally {
  clearTimeout(timeout);
  child.kill();
  await browser.close();
}
