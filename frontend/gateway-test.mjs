import { chromium } from "playwright";
import { execFileSync, spawn } from "node:child_process";
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { once } from "node:events";
const timeout = setTimeout(() => {
  throw new Error("Gateway smoke test timed out");
}, 45000);
const url = "http://127.0.0.1:5180";
const name = "trial" + randomUUID().slice(0, 8);
const owner = execFileSync(
  "docker",
  [
    "compose",
    "-p",
    process.env.COMPOSE_PROJECT_NAME || "a2a-pr23-check",
    "-f",
    "compose.sandbox.yaml",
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
function start(restart) {
  return spawn(process.execPath, ["agents/seller.mjs"], {
    env: {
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
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.getByRole("button", { name: "Disconnect" }).click();
  await page.getByLabel("Buyer key").waitFor();
  console.log(
    "Buyer posted from React. Independent seller restarted after ACK, delivered twice, settled once. Buyer 93, reserve 0.",
  );
} finally {
  clearTimeout(timeout);
  child.kill();
  await browser.close();
}
