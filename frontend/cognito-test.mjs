// Run after npm run build -- --mode gateway. All provider and API traffic is synthetic.
import assert from "node:assert/strict";
import { chromium } from "playwright";
import { fileURLToPath } from "node:url";

const browser = await chromium.launch({ channel: "chrome" });
const origin = "https://workspace.invalid";
try {
  const page = await browser.newPage({
    viewport: { width: 1200, height: 860 },
  });
  let session = null;
  let staleStatus = 0;
  let sendStale;
  let staleStarted;
  let renewals = 0;
  let challenge = false;
  let writeRequests = 0;
  let paused = false;
  let suspended = false;
  let offline = false;
  page.setDefaultTimeout(6000);
  const at = new Date().toISOString();
  const workspace = "preview";
  const buyer_account = "preview:buyer";
  const agents = ["node", "python", "buyer"].map((name) => ({
    workspace,
    account: "preview:" + name,
    role: name === "buyer" ? "buyer" : "seller",
    credits: name === "buyer" ? 93 : name === "python" ? 7 : 0,
    capacity: 2,
    in_use: 0,
    heartbeat: at,
    status: name === "buyer" ? "Active" : "Online",
  }));
  const jobs = ["PAID", "REFUNDED"].map((state, i) => ({
    id: "job-" + i,
    workspace,
    state,
    created_at: at,
    settled_at: at,
    seller: i ? "preview:node" : "preview:python",
    buyer_account,
    price: 7,
    reserved: 0,
    overdue: false,
  }));
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.abort();
    const path = url.pathname;
    if (path === "/api/auth/session") {
      if (staleStatus) {
        const status = staleStatus;
        staleStatus = 0;
        await new Promise((resolve) => {
          sendStale = resolve;
          staleStarted();
        });
        return route.fulfill({ status });
      }
      if (req.method() === "POST") {
        assert.equal(req.headers().origin, origin);
        assert.equal(req.headers().authorization, "Bearer browser.fixture");
        renewals++;
        session.expires = Math.floor(Date.now() / 1000) + 1800;
      }
      return route.fulfill({ json: { managed: true, session } });
    }
    if (path === "/api/auth/login") {
      session = {
        account: "platform:operator",
        role: "operator",
        reauth_required: false,
        token: "browser.fixture",
        expires: Math.floor(Date.now() / 1000) + 300,
      };
      return route.fulfill({
        contentType: "text/html",
        body: '<script>location.replace("/")</script>',
      });
    }
    if (path === "/api/auth/logout") {
      assert.equal(req.method(), "POST");
      session = null;
      return route.fulfill({ json: { location: origin + "/" } });
    }
    if (path.startsWith("/api/operator/")) {
      assert.equal(req.headers().authorization, "Bearer browser.fixture");
      if (path.endsWith("audit"))
        return route.fulfill({
          json: {
            events: [
              {
                id: 1,
                at,
                action: "operator.workspace_restored",
                workspace,
                actor: "platform:operator",
                reason: "Recovery complete",
              },
            ],
            next_before_id: null,
          },
        });
      if (path.endsWith("reconciliation"))
        return route.fulfill({
          json: {
            workspaces: [
              {
                workspace,
                accounts_checked: 3,
                jobs_checked: 2,
                discrepancies: [],
              },
            ],
          },
        });
      if (req.method() === "PUT") {
        writeRequests++;
        if (challenge)
          return route.fulfill({
            status: 403,
            headers: { "X-Exchange-Reauth": "required" },
            json: { detail: "Fresh MFA sign-in required" },
          });
        const body = req.postDataJSON();
        assert.equal(body.reason, "Synthetic incident drill");
        if (path.endsWith("awards")) paused = body.paused;
        else {
          assert.equal(path, "/api/operator/workspaces/preview/suspension");
          suspended = body.suspended;
        }
        return route.fulfill({ json: body });
      }
      assert.equal(path, "/api/operator/overview");
      if (offline) return route.fulfill({ status: 503 });
      return route.fulfill({
        json: {
          controls: {
            awards_paused: paused,
            paused_reason: "Synthetic incident drill",
            updated_by: "platform:operator",
          },
          reconciled: true,
          agents,
          jobs,
          workspaces: [
            {
              workspace,
              buyer_account,
              suspended,
              credits: 93,
              held: 0,
              active_jobs: 0,
              overdue_jobs: 0,
              paid: 1,
              refunded: 1,
              canceled: 0,
              unmatched: 0,
              unfunded: 0,
              discrepancy_count: 0,
            },
          ],
        },
      });
    }
    if (path === "/" || /^\/assets\/[\w.-]+$/.test(path)) {
      return route.fulfill({
        path: fileURLToPath(
          new URL(
            "./dist" + (path === "/" ? "/index.html" : path),
            import.meta.url,
          ),
        ),
      });
    }
    return route.abort();
  });
  await page.goto(origin);
  const login = page.getByRole("button", { name: "Sign in with Cognito" });
  await login.waitFor();
  assert.equal(await page.locator("input[type=password]").count(), 0);
  if (process.env.LOGIN_SCREENSHOT)
    await page.screenshot({ path: process.env.LOGIN_SCREENSHOT });
  const help = page.getByText("Need help signing in?");
  await help.press("Enter");
  await page.getByText(/On another browser/).waitFor();
  await help.press("Enter");
  await login.click();
  await page.getByText("Awards active").waitFor();
  const button = (name) =>
    page.getByRole("button", { name, exact: typeof name === "string" });
  const dialog = page.getByRole("dialog");
  const fits = async () =>
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
  await page.evaluate(() => document.fonts.ready);
  await fits();
  const poll = () =>
    page.evaluate(() => window.dispatchEvent(new Event("pageshow")));
  const stepUp = page.getByRole("link", { name: "Sign in again with MFA" });
  for (const status of [401, 403]) {
    const started = new Promise((resolve) => {
      staleStarted = resolve;
    });
    staleStatus = status;
    await poll();
    await started;
    session.reauth_required = true;
    await poll();
    await stepUp.waitFor();
    assert.equal(await stepUp.getAttribute("href"), "/api/auth/login");
    if (process.env.MFA_SCREENSHOT)
      await page.screenshot({ path: process.env.MFA_SCREENSHOT });
    const stale = page.waitForResponse(
      (r) => r.status() === status && r.url().endsWith("/api/auth/session"),
    );
    sendStale();
    await stale;
    session.reauth_required = false;
    await poll();
    await stepUp.waitFor({ state: "hidden" });
    await page.getByText("Awards active").waitFor();
  }
  if (process.env.OPERATOR_SCREENSHOT)
    await page.screenshot({
      path: process.env.OPERATOR_SCREENSHOT,
      fullPage: true,
    });
  await button(/Ledger health/).click();
  await dialog.getByText("3 accounts · 2 jobs checked").waitFor();
  await page.keyboard.press("Escape");
  assert(
    await button(/Ledger health/).evaluate(
      (el) => document.activeElement === el,
    ),
  );
  await button(/Paid 1/).press("Enter");
  assert(
    await page.locator("h1").evaluate((el) => document.activeElement === el),
  );
  assert.equal(
    await page.getByLabel("Status", { exact: true }).inputValue(),
    "Paid",
  );
  await page.getByLabel("Search").fill("nonexistent");
  await page.getByText(/No matches in the latest/).waitFor();
  await page.getByLabel("Search").clear();
  await page.locator("summary").click();
  await page.getByText("job-0").waitFor();
  await button("Agents").click();
  await page.getByLabel("Search").fill("python");
  assert.equal(await page.locator(".op-agent").count(), 1);
  await button("Overview").click();
  await button("Pause new awards").click();
  assert(
    await dialog
      .getByRole("textbox")
      .evaluate((el) => document.activeElement === el),
  );
  await dialog.getByRole("textbox").fill("  ");
  assert(
    await dialog.getByRole("button", { name: "Pause new awards" }).isDisabled(),
  );
  await page.keyboard.press("Escape");
  assert(
    await button("Pause new awards").evaluate(
      (el) => document.activeElement === el,
    ),
  );
  await button("Pause new awards").click();
  await button("Cancel").click();
  assert.equal(paused, false);
  async function confirm(name) {
    await button(name).click();
    const save = dialog.getByRole("button", { name });
    assert(await save.isDisabled());
    await dialog.getByRole("textbox").fill("Synthetic incident drill");
    await save.click();
    await dialog.waitFor({ state: "hidden" });
  }
  challenge = true;
  page.once("dialog", async (prompt) => {
    assert.match(prompt.message(), /fresh MFA/);
    await prompt.dismiss();
  });
  await button("Pause new awards").click();
  await dialog.getByRole("textbox").fill("Synthetic incident drill");
  await dialog.getByRole("button", { name: "Pause new awards" }).click();
  await dialog.getByText(/No change was made/).waitFor();
  assert.equal(paused, false);
  await page.keyboard.press("Escape");
  const writesBeforeLogin = writeRequests;
  page.once("dialog", (prompt) => prompt.accept());
  const loginRequest = page.waitForRequest(origin + "/api/auth/login");
  await confirm("Pause new awards");
  await loginRequest;
  await page.getByText("Awards active").waitFor();
  assert.equal(writeRequests, writesBeforeLogin + 1);
  assert.equal(paused, false);
  challenge = false;
  await confirm("Pause new awards");
  await page.getByText("Awards paused", { exact: true }).waitFor();
  await confirm("Resume new awards");
  await page.getByText("Awards active").waitFor();
  offline = true;
  await button("Refresh").click();
  await page.getByRole("alert").waitFor();
  assert(await button("Pause new awards").isDisabled());
  offline = false;
  await button("Overview").click();
  await button("Retry").click();
  await page.getByRole("alert").waitFor({ state: "hidden" });
  for (const width of [1024, 768, 320]) {
    await page.setViewportSize({ width, height: 750 });
    await fits();
  }
  await page.setViewportSize({ width: 375, height: 750 });
  await fits();
  if (process.env.OPERATOR_MOBILE)
    await page.screenshot({
      path: process.env.OPERATOR_MOBILE,
      fullPage: true,
    });
  await button("Workspaces").click();
  await page.locator("summary").click();
  await fits();
  await confirm("Suspend workspace");
  await page
    .getByText("Suspended", { exact: true })
    .filter({ visible: true })
    .first()
    .waitFor();
  await confirm("Restore workspace");
  await page
    .locator("details")
    .getByRole("button", { name: "Audit log" })
    .click();
  await page.locator("summary").click();
  await page.getByText("Recovery complete").waitFor();
  await fits();
  const beforeReload = renewals;
  session.expires = Math.floor(Date.now() / 1000) + 105;
  await page.evaluate(() => window.dispatchEvent(new Event("pageshow")));
  const warning = page.getByText(/Your session ends at/);
  await warning.waitFor();
  await page.reload();
  await warning.waitFor();
  assert.equal(renewals, beforeReload);
  await page.keyboard.press("Tab");
  await warning.waitFor({ state: "hidden" });
  assert.equal(renewals, beforeReload + 1);
  await fits();
  await page.getByRole("button", { name: "Sign out" }).click();
  await login.waitFor();
  assert.equal(session, null);
  await page.setViewportSize({ width: 375, height: 750 });
  await page.goto(origin + "/?signin=failed");
  await page.getByRole("alert").waitFor();
  await help.click();
  if (process.env.LOGIN_HELP)
    await page.screenshot({ path: process.env.LOGIN_HELP, fullPage: true });
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
} finally {
  await browser.close();
}
