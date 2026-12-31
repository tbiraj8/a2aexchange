// Run after npm run build -- --mode gateway. All provider and API traffic is synthetic.
import assert from "node:assert/strict";
import { chromium } from "playwright";
import { fileURLToPath } from "node:url";

const browser = await chromium.launch({ channel: "chrome" });
const origin = "https://workspace.invalid";
try {
  const page = await browser.newPage({
    viewport: { width: 1200, height: 760 },
  });
  let session = null;
  let paused = false;
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.abort();
    const path = url.pathname;
    if (path === "/api/auth/session")
      return route.fulfill({ json: { managed: true, session } });
    if (path === "/api/auth/login") {
      session = {
        account: "platform:operator",
        role: "operator",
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
      if (path.endsWith("awards")) paused = req.postDataJSON().paused;
      return route.fulfill({
        json: {
          controls: { awards_paused: paused },
          reconciled: true,
          workspaces: [
            { workspace: "preview", active_jobs: 0, held: 0, overdue_jobs: 0 },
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
  await login.click();
  await page.getByText("Awards active").waitFor();
  await page
    .getByLabel("Reason for changing awards")
    .fill("Synthetic incident drill");
  await page.getByRole("button", { name: "Pause new awards" }).click();
  await page.getByText("Awards paused").waitFor();
  await page.getByRole("button", { name: "Sign out" }).click();
  await login.waitFor();
  assert.equal(session, null);
  await page.setViewportSize({ width: 375, height: 750 });
  await page.goto(origin + "/?signin=failed");
  await page.getByRole("alert").waitFor();
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
} finally {
  await browser.close();
}
