import { chromium } from "playwright";
import { execFileSync, spawn } from "node:child_process";
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { join, dirname } from "node:path";
import { once } from "node:events";
const timeout = setTimeout(() => {
  throw new Error("Gateway smoke test timed out");
}, 75000);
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
async function grant(per_job, daily) {
  const response = await fetch(url + "/api/grant", {
    method: "PUT",
    headers: {
      Authorization: "Bearer " + owner,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ per_job, daily, sellers: null }),
  });
  assert.equal(response.status, 200);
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
  assert.equal(
    await page.getByLabel("Seller selection").inputValue(),
    "best_value",
  );
  // Owner changes the grant between rendering the form and submitting it.
  await page.route(
    "**/api/message:send",
    async (route) => {
      await grant(8, 100);
      await route.continue();
    },
    { times: 1 },
  );
  await page.getByRole("button", { name: "Post job" }).click();
  await page.getByText("Budget exceeds per-job spending cap").waitFor();
  assert.equal(await page.getByLabel("Budget (cr)").isEnabled(), true);
  await page.getByLabel("Budget (cr)").fill("8");
  await page.getByLabel("Deadline (sec)").fill("60");
  // Lose a successful response after the server has committed the job.
  let submitted;
  await page.route(
    "**/api/message:send",
    async (route) => {
      const body = route.request().postDataJSON();
      // Simulate a layout-tagged order from an API buyer on both submissions.
      const tagged = structuredClone(body);
      tagged.message.parts[0].data.layout_id = "form_A";
      const result = await route.fetch({ postData: tagged });
      assert.equal(result.status(), 200);
      if (submitted) return route.fulfill({ response: result });
      submitted = body;
      await route.abort();
    },
    { times: 2 },
  );
  const exit = once(child, "exit");
  await page.getByRole("button", { name: "Post job" }).click();
  const retry = page.getByRole("button", { name: "Retry request" });
  await retry.waitFor();
  const retried = page.waitForRequest("**/api/message:send");
  await retry.click();
  assert.deepEqual((await retried).postDataJSON(), submitted);
  await page.getByText("RESERVED", { exact: true }).first().waitFor();
  assert.equal((await exit)[0], 0);
  await page.getByText(/Award acknowledged. Waiting for the seller/).waitFor();
  if (process.env.STAGE_SCREENSHOT)
    await page.screenshot({
      path: process.env.STAGE_SCREENSHOT,
      fullPage: true,
    });
  const tab = (name) =>
    page
      .getByRole("navigation")
      .getByRole("button", { name, exact: true })
      .click();
  for (const name of ["Agents", "SLO & reliability", "Ledger", "Settings"]) {
    assert.equal(
      await page.getByRole("button", { name, exact: true }).count(),
      0,
    );
  }
  await tab("Benchmarks");
  assert.equal(
    await page
      .getByRole("table", { name: "Provider comparison" })
      .locator("tbody tr")
      .count(),
    8,
  );
  await page.getByLabel("Focus strategy").selectOption("fastest");
  await page.getByRole("button", { name: "Run comparison" }).click();
  await page.getByRole("heading", { name: /Fastest ·/ }).waitFor();
  await page.getByLabel("Focus strategy").selectOption("best_value");
  await page.getByRole("button", { name: "Run comparison" }).click();
  await page.getByRole("heading", { name: /Best Value ·/ }).waitFor();
  if (process.env.BENCHMARK_SCREENSHOT)
    await page.screenshot({
      path: process.env.BENCHMARK_SCREENSHOT,
      fullPage: true,
    });
  await tab("Overview");
  await page.locator(".ops .job-list").getByText("Awaiting result").waitFor();
  if (process.env.OPS_SCREENSHOT)
    await page.screenshot({ path: "evidence/operations.png", fullPage: true });
  await tab("Marketplace");
  child = start(true);
  const replay = once(child.stdout, "data");
  await page.getByText("PAID", { exact: true }).first().waitFor();
  assert.match(String((await replay)[0]), /PAID 2/);
  await page.getByText(/Maple Wire/).waitFor();
  assert.match(await page.locator(".cash").innerText(), /93 cr.*0 cr/s);
  if (process.env.GATEWAY_SCREENSHOT)
    await page.screenshot({ path: "evidence/gateway.png", fullPage: true });
  await tab("Jobs");
  await page.locator(".ops .job-list button").click();
  await page.locator(".trace").getByText("SETTLE · 7 cr").waitFor();
  assert.equal(await page.getByText(/The exchange countered/).count(), 0);
  await tab("Marketplace");
  await grant(7, 7);
  const capped = page.getByRole("button", { name: "Daily limit reached" });
  await capped.waitFor();
  assert.equal(await capped.isDisabled(), true);
  const replayJob = page.getByRole("button", {
    name: /Replay exceeds current per-job limit/,
  });
  assert.equal(await replayJob.isDisabled(), true);
  if (process.env.PREVIEW_SCREENSHOT)
    await page.screenshot({
      path: process.env.PREVIEW_SCREENSHOT,
      fullPage: true,
    });
  await grant(8, 100);
  await page.getByRole("button", { name: "Post job" }).waitFor();
  const stopped = once(child, "exit");
  child.kill();
  await stopped;
  await page.getByLabel("Deadline (sec)").fill("15");
  const replayRequest = page.waitForRequest("**/api/message:send");
  await page.getByRole("button", { name: /Replay as new job/ }).click();
  const order = (await replayRequest).postDataJSON().message;
  assert.notEqual(order.messageId, submitted.message.messageId);
  assert.deepEqual(order.parts[0].data, {
    ...submitted.message.parts[0].data,
    deadline_seconds: 60,
    layout_id: "form_A",
    weights: null,
  });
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
  await page.getByRole("button", { name: "Disconnect" }).click();
  await page.getByLabel("Workspace role").selectOption("Owner");
  await page.getByLabel("Owner key").fill(owner);
  await page.getByRole("button", { name: "Connect" }).click();
  await page.getByRole("heading", { name: "Active assignments" }).waitFor();
  await tab("Agents");
  await page.getByText("100.0%").waitFor();
  await page
    .getByText(/Owner rejections and delivery timeouts count as refunds/)
    .waitFor();
  if (process.env.AGENTS_SCREENSHOT)
    await page.screenshot({
      path: process.env.AGENTS_SCREENSHOT,
      fullPage: true,
    });
  await page.getByRole("button", { name: "Pause North" }).click();
  await page.getByRole("button", { name: "Resume North" }).click();
  await page.getByRole("button", { name: "Pause North" }).waitFor();
  await tab("Settings");
  await page.getByLabel("Daily (cr, UTC)").fill("7");
  assert.equal(
    await page
      .getByLabel("Per job (cr)")
      .evaluate((input) => input.validity.rangeOverflow),
    true,
  );
  await page.getByLabel("Daily (cr, UTC)").fill("75");
  await page.route(
    "**/api/operations/limits",
    (route) =>
      route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Temporary save failure" }),
      }),
    { times: 1 },
  );
  await page.getByRole("button", { name: "Save limits" }).click();
  await page.getByText("Temporary save failure").waitFor();
  assert.equal(await page.getByLabel("Daily (cr, UTC)").inputValue(), "75");
  const nextPoll = page.waitForResponse(
    (r) => r.url().endsWith("/api/operations") && r.status() === 200,
  );
  await nextPoll;
  await page.evaluate(
    () =>
      new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)),
      ),
  );
  assert.equal(await page.getByLabel("Daily (cr, UTC)").inputValue(), "75");
  await page.route(
    "**/api/operations",
    (route) =>
      route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Temporary outage" }),
      }),
    { times: 1 },
  );
  await page.getByText("Temporary outage").waitFor();
  assert.equal(await page.getByLabel("Daily (cr, UTC)").inputValue(), "75");
  await page.getByRole("button", { name: "Save limits" }).click();
  await page.getByText("Changes saved.").waitFor();
  assert.equal(await page.getByLabel("Daily (cr, UTC)").inputValue(), "75");
  await page.getByLabel("Target compliance (%)").fill("97");
  await page.route(
    "**/api/operations/objectives",
    (route) =>
      route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Objectives save failure" }),
      }),
    { times: 1 },
  );
  await page.getByRole("button", { name: "Save objectives" }).click();
  await page.getByText("Objectives save failure").waitFor();
  assert.equal(
    await page.getByLabel("Target compliance (%)").inputValue(),
    "97",
  );
  await page.getByRole("button", { name: "Save objectives" }).click();
  await page.getByText("Changes saved.").waitFor();
  await tab("SLO & reliability");
  await page.getByText(/Target 97%/).waitFor();
  await tab("Ledger");
  await page.getByRole("button", { name: /SETTLE/ }).click();
  await page
    .locator(".trace")
    .getByText(/processing/)
    .waitFor();
  await page
    .locator(".trace")
    .getByText(/All fields verified/)
    .waitFor();
  assert.equal(await page.getByText(/Maple Wire/).count(), 0);
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  if (process.env.OPS_SCREENSHOT) {
    await page.setViewportSize({ width: 1240, height: 850 });
    await page.screenshot({
      path: "evidence/operations-timeline.png",
      fullPage: true,
    });
  }
  for (const status of [401, 403]) {
    if (status === 403) {
      await page.getByLabel("Owner key").fill(owner);
      await page.getByRole("button", { name: "Connect" }).click();
    }
    await tab("Settings");
    await page.route(
      "**/api/operations/limits",
      (route) => route.fulfill({ status }),
      { times: 1 },
    );
    await page.getByRole("button", { name: "Save limits" }).click();
    await page.getByLabel("Owner key").waitFor();
    assert.equal(await page.getByLabel("Owner key").inputValue(), "");
  }
  await page.getByLabel("Workspace role").selectOption("Buyer");
  await page.getByLabel("Buyer key").fill(buyer.token);
  await page.getByRole("button", { name: "Connect" }).click();
  child = start(true);
  await page.getByLabel("Seller selection").selectOption("custom");
  await page.getByLabel("Cost (%)").fill("20");
  await page.getByLabel("Speed (%)").fill("20");
  await page.getByText("Upload a redacted invoice").click();
  await page
    .getByLabel("Invoice file")
    .setInputFiles("tests/fixtures/redacted.txt");
  await page.getByLabel(/I have approval/).check();
  const upload = page.getByRole("button", { name: "Upload invoice" });
  await page.route(
    "**/api/documents",
    (route) =>
      route.fulfill({
        status: 502,
        contentType: "text/html",
        body: "<html>Bad gateway</html>",
      }),
    { times: 1 },
  );
  await upload.click();
  await page
    .getByText("Document request failed (502). Please retry.")
    .waitFor();
  assert.equal(await page.getByLabel(/I have approval/).isChecked(), true);
  assert.match(
    await page.getByLabel("Invoice file").inputValue(),
    /redacted.txt$/,
  );
  await upload.click();
  await page.getByText(/Owner review required ·/).waitFor();
  await page.getByRole("button", { name: "Post job" }).click();
  await page.getByText(/Owner review ·/).waitFor();
  assert.match(await page.locator(".cash").innerText(), /86 cr.*7 cr/s);
  if (process.env.ROUTING_SCREENSHOT)
    await page.screenshot({
      path: process.env.ROUTING_SCREENSHOT,
      fullPage: true,
    });
  await page.getByRole("button", { name: "Disconnect" }).click();
  await page.getByLabel("Workspace role").selectOption("Owner");
  await page.getByLabel("Owner key").fill(owner);
  await page.getByRole("button", { name: "Connect" }).click();
  await tab("Jobs");
  await page.getByText("Owner review required").click();
  await page
    .getByText(/Copper Works/, { exact: false })
    .first()
    .waitFor();
  await page.getByText("total_cents · 3105 ($31.05)").waitFor();
  await page.getByLabel("Reason", { exact: true }).fill("Compared with source");
  let submittedOnEnter = false;
  const onReviewRequest = (req) => {
    if (req.method() === "PUT" && req.url().includes("/review"))
      submittedOnEnter = true;
  };
  page.on("request", onReviewRequest);
  await page.getByLabel("Reason", { exact: true }).press("Enter");
  await page.waitForTimeout(200);
  page.off("request", onReviewRequest);
  assert.equal(submittedOnEnter, false);
  await page.getByRole("button", { name: "Reject and refund" }).click();
  await page
    .locator(".trace")
    .getByText(/Review rejected/)
    .waitFor();
  // An older active review must not hide the gap after 100 recent closures.
  const history = Array.from({ length: 151 }, (_, index) => ({
    id: randomUUID(),
    created_at: new Date(Date.now() - index * 1000).toISOString(),
    state: index === 150 ? "RESERVED" : "PAID",
    stage: index === 150 ? "review_required" : "closed",
  }));
  await page.route("**/api/operations", async (route) => {
    const response = await route.fetch();
    const summary = await response.json();
    summary.jobs = [history[150], ...history.slice(0, 100)];
    await route.fulfill({ response, json: summary });
  });
  await page.route(
    (url) => url.pathname === "/api/operations/jobs",
    async (route) => {
      const params = new URL(route.request().url()).searchParams;
      const before = params.get("before_id");
      const start = history.findIndex((job) => job.id === before) + 1;
      const jobs = history.slice(start, start + Number(params.get("limit")));
      await route.fulfill({
        json: {
          jobs,
          next_before_id:
            start + jobs.length < history.length ? jobs.at(-1).id : null,
        },
      });
    },
  );
  await page.getByRole("button", { name: "Load older jobs" }).click();
  await page
    .locator(".job-list")
    .getByText(history[149].id.slice(0, 8))
    .waitFor();
  assert.equal(await page.locator(".job-list button").count(), 151);
  // Simulate a burst larger than the most recent audit page.
  let newest = 100;
  let failOlder = true;
  await page.route("**/api/operations/audit?*", async (route) => {
    const before = new URL(route.request().url()).searchParams.get("before_id");
    if (before && failOlder) {
      failOlder = false;
      return route.fulfill({
        status: 503,
        json: { detail: "Older events unavailable" },
      });
    }
    const top = before ? Number(before) - 1 : newest;
    const events = Array.from({ length: Math.min(top, 50) }, (_, i) => ({
      id: top - i,
      actor: "trial:owner",
      action: "audit-event-" + (top - i),
      at: "2026-12-31T00:00:00Z",
    }));
    await route.fulfill({
      json: { events, next_before_id: top > 50 ? top - 49 : null },
    });
  });
  await tab("Audit");
  const more = page.getByRole("button", { name: "Load older events" });
  const refresh = page.waitForResponse(
    (r) => !failOlder && r.url().endsWith("operations/audit?limit=50"),
  );
  await more.click();
  await refresh;
  await page.getByText("Older events unavailable").waitFor();
  if (process.env.AUDIT_SCREENSHOT)
    await page.screenshot({
      path: process.env.AUDIT_SCREENSHOT,
      fullPage: true,
    });
  newest = 50;
  await more.waitFor({ state: "hidden" });
  assert.equal(await page.getByText("Older events unavailable").count(), 0);
  newest = 100;
  await more.click();
  await page.getByText("audit-event-1", { exact: true }).waitFor();
  newest = 151;
  await page.getByText("audit-event-101", { exact: true }).waitFor();
  assert.deepEqual(
    await page.getByText(/^audit-event-/).allTextContents(),
    Array.from({ length: 151 }, (_, i) => "audit-event-" + (151 - i)),
  );
  console.log(
    "Best Value settled once after restart. Custom review held and refunded 7 credits.",
  );
} finally {
  clearTimeout(timeout);
  child.kill();
  await browser.close();
}
