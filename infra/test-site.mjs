// Serve only the hosted build via Playwright routing. No live AWS calls.
import { chromium } from "../frontend/node_modules/playwright/index.mjs";
import { readdirSync, readFileSync } from "node:fs";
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
  const applications = [];
  const publicPages = readdirSync(
    new URL("../frontend/dist-hosted/", import.meta.url),
  )
    .filter((file) => file.endsWith(".html"))
    .map((file) => (file === "index.html" ? "/" : "/" + file.slice(0, -5)));
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.href === "https://pilot.a2aexchange.net/applications") {
      const headers = {
        "Access-Control-Allow-Origin": "https://a2aexchange.net",
        "Access-Control-Allow-Headers": "content-type",
        "Access-Control-Allow-Methods": "POST",
      };
      if (route.request().method() === "OPTIONS")
        return route.fulfill({ status: 204, headers });
      assert.equal(route.request().method(), "POST");
      applications.push(route.request().postDataJSON());
      return route.fulfill({ status: 202, headers, body: "{}" });
    }
    if (
      url.origin !== "https://a2aexchange.net" ||
      !(
        url.pathname === "/openapi.json" ||
        url.pathname === "/favicon.ico" ||
        publicPages.includes(url.pathname) ||
        url.pathname.startsWith("/assets/")
      )
    ) {
      errors.push(url.pathname);
      return route.abort();
    }
    const file =
      url.pathname === "/"
        ? "index.html"
        : publicPages.includes(url.pathname)
          ? url.pathname.slice(1) + ".html"
          : url.pathname.slice(1);
    return route.fulfill({
      path: new URL("../frontend/dist-hosted/" + file, import.meta.url)
        .pathname,
      headers: {
        ...(url.pathname === "/favicon.ico"
          ? { "Content-Type": "image/x-icon" }
          : {}),
        "Content-Security-Policy": policy,
        "X-Content-Type-Options": "nosniff",
      },
    });
  });
  const checkWorkspaceLogin = async () => {
    const link = page
      .locator("header")
      .getByRole("link", { name: "Sign in to the private workspace" });
    assert.equal(
      await link.getAttribute("href"),
      "https://app.a2aexchange.net/",
    );
    assert(await link.isVisible());
    assert(
      await link.evaluate((el) => {
        const r = el.getBoundingClientRect();
        return (
          r.left >= 0 &&
          r.right <= innerWidth &&
          r.height >= 40 &&
          el.contains(
            document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2),
          )
        );
      }),
      "Workspace sign-in must be visible and clickable",
    );
  };
  await page.goto("https://a2aexchange.net/");
  await page
    .getByRole("heading", { name: "The transaction layer for AI agents" })
    .waitFor({ timeout: 3000 });
  await checkWorkspaceLogin();
  assert.equal(await page.getByRole("button", { name: "Post job" }).count(), 0);
  assert.match(
    await page.locator(".hero .intro").innerText(),
    /self-hosted developer preview.*hosted API access is restricted/is,
  );
  assert.match(
    await page.locator(".evidence").innerText(),
    /scripted the outcomes.*do not measure extraction accuracy/is,
  );
  assert.match(await page.locator(".intro p").innerText(), /simulated credits/);
  assert.match(
    await page.locator(".hero .caption").innerText(),
    /browser simulation\s+uses a synthetic invoice with known answers/,
  );
  assert.match(await page.locator(".roles").innerText(), /human approval/);
  assert.equal(await page.locator(".command code").innerText(), "make preview");
  await page.getByRole("button", { name: "1¢ off" }).click();
  assert.equal(
    await page.locator("#receipt").innerText(),
    "7 credits refunded",
  );
  assert.ok(await page.getByLabel("1¢ off").isChecked());
  await page.getByLabel("Correct").check();
  assert.equal(
    await page.locator("#receipt").innerText(),
    "7 credits paid to Standard",
  );
  const appearance = page.getByRole("combobox", { name: "Appearance" });
  const currentTheme = () => page.locator("html").getAttribute("data-theme");
  assert.equal(await appearance.inputValue(), "system");
  await page.emulateMedia({ colorScheme: "dark" });
  await page.locator('html[data-theme="dark"]').waitFor();
  await appearance.selectOption("light");
  await page.reload();
  assert.equal(await currentTheme(), "light");
  assert.equal(await appearance.inputValue(), "light");
  await appearance.selectOption("dark");
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("https://a2aexchange.net/demo");
  await appearance.waitFor();
  assert.equal(await currentTheme(), "dark");
  assert.equal(await appearance.inputValue(), "dark");
  const checkDarkLink = async (link) => {
    const contrast = await link.evaluate((element) => {
      function luminance(rgb) {
        const [r, g, b] = rgb.match(/\d+/g).map((value) => {
          const c = Number(value) / 255;
          return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      }
      const surface = element.closest(".card, footer");
      const text = luminance(getComputedStyle(element).color);
      const background = luminance(getComputedStyle(surface).backgroundColor);
      return (text + 0.05) / (background + 0.05);
    });
    assert.ok(
      contrast >= 4.5,
      `Low link contrast on ${page.url()}: ${contrast}`,
    );
  };
  await page.getByRole("button", { name: "Benchmarks" }).click();
  await checkDarkLink(page.getByRole("link", { name: "Export JSON" }));
  await page.goto("https://a2aexchange.net/about");
  await checkDarkLink(page.locator("footer a[aria-current]"));
  await page.goto("https://a2aexchange.net/developers");
  assert.equal(await currentTheme(), "dark");
  await appearance.selectOption("system");
  assert.equal(await currentTheme(), "light");
  await page.goto("https://a2aexchange.net/");
  const outcome = page.locator("#outcome");
  assert.match(await outcome.innerText(), /7 credits paid to Standard/);
  await page.getByLabel("1¢ off").check();
  assert.match(
    await outcome.innerText(),
    /7 credits refunded.*\$17.35 instead of \$17.34/s,
  );
  await page.getByLabel("Late", { exact: true }).check();
  assert.match(await outcome.innerText(), /No result arrived/);
  await page.getByLabel("Correct", { exact: true }).check();
  assert.match(await outcome.innerText(), /7 credits paid to Standard/);
  const run = JSON.parse(
    readFileSync(
      new URL("../evidence/benchmark.json", import.meta.url),
      "utf8",
    ),
  );
  assert.equal(
    await page.locator("figcaption span").innerText(),
    Object.values(run.outcomes).reduce((a, b) => a + b, 0) + " jobs",
  );
  const outcomes = ["PAID", "REFUNDED", "UNMATCHED"].map(
    (name) => run.outcomes[name] + " " + name.toLowerCase(),
  );
  for (const [name, count] of Object.entries(run.outcomes)) {
    assert.equal(
      await page.locator("#chart i." + name.toLowerCase()).count(),
      count,
    );
  }
  assert.deepEqual(await page.locator("figure li").allTextContents(), outcomes);
  assert.equal(
    await page.locator("#chart i").count(),
    Object.values(run.outcomes).reduce((a, b) => a + b, 0),
  );
  await page.getByRole("link", { name: "Join the pilot" }).click();
  assert.equal(new URL(page.url()).hash, "#pilot");
  const pilot = page.getByRole("region", { name: "Join the pilot" });
  const note = pilot.locator('input[name="note"]');
  await pilot.getByRole("combobox").selectOption("100–999");
  await note.fill("Buyer draft");
  await appearance.selectOption("dark");
  assert.equal(await note.inputValue(), "Buyer draft");
  await appearance.selectOption("system");
  await pilot.getByRole("radio", { name: "Seller" }).check();
  assert.equal(await note.inputValue(), "");
  assert.equal(await pilot.getByRole("combobox").inputValue(), "");
  await note.fill("Seller draft");
  await pilot.getByRole("radio", { name: "Buyer" }).check();
  assert.equal(await note.inputValue(), "Buyer draft");
  assert.equal(await pilot.getByRole("combobox").inputValue(), "100–999");
  await note.clear();
  for (const role of ["buyer", "seller"]) {
    await pilot.getByRole("radio", { name: role }).check();
    await pilot.getByLabel("Name", { exact: true }).fill("Test User");
    await pilot.getByLabel("Organization", { exact: true }).fill("Example");
    await pilot.getByLabel("Work email").fill("test@example.org");
    const profile = role === "buyer" ? "100–999" : "PDF";
    await pilot.getByRole("combobox").selectOption(profile);
    const submit = pilot.getByRole("button");
    await submit.click();
    assert.equal(applications.length, role === "buyer" ? 0 : 1);
    await pilot.getByRole("checkbox").check();
    await submit.click();
    await pilot
      .getByText(/Thank you for your interest/)
      .waitFor({ timeout: 3000 });
    assert.deepEqual(applications.at(-1), {
      role,
      name: "Test User",
      email: "test@example.org",
      organization: "Example",
      profile,
      note: "",
      consent: true,
      website: "",
    });
    await page.reload();
  }
  for (const route of ["how-it-works", "benchmarks", "about", "security"]) {
    await page
      .locator('footer a[href="/' + route + '"]')
      .first()
      .click();
    assert.equal(new URL(page.url()).pathname, "/" + route);
    await page.setViewportSize({ width: 375, height: 850 });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    if (route === "about") {
      const contents = page.getByRole("button", { name: "On this page" });
      const sdk = page.locator('aside a[href="#sdk"]');
      assert.equal(await sdk.isVisible(), false);
      await contents.press("Enter");
      assert.ok(await sdk.isVisible());
      await contents.press("Space");
      assert.equal(await sdk.isVisible(), false);
      await page.setViewportSize({ width: 1280, height: 850 });
      assert.ok(await sdk.isVisible());
    }
    await page.locator("header .brand").click();
  }
  await page.reload();
  await page.evaluate(() => document.fonts.ready);
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    const links = page.locator('footer a[href^="/"]:visible');
    const paths = await links.evaluateAll((items) =>
      items.map((a) => a.getAttribute("href")),
    );
    for (const route of publicPages) {
      assert.ok(
        paths.includes(route),
        `Missing footer link to ${route} at ${width}px`,
      );
    }
    if (process.env.HOME_SCREENSHOT) {
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({
        path:
          "evidence/workspace-link-" +
          (width === 1280 ? "desktop" : "mobile") +
          ".png",
        clip: { x: 0, y: 0, width, height: 730 },
      });
      await pilot.screenshot({ path: "evidence/pilot-" + width + ".png" });
      await page.evaluate(() => window.scrollTo(0, 0));
      const height = await page.evaluate(
        () => document.documentElement.scrollHeight,
      );
      await page.setViewportSize({ width, height });
      await page.screenshot({ path: "evidence/home-" + width + ".png" });
    }
  }
  for (const [width, height] of [
    [320, 480],
    [375, 568],
    [667, 375],
  ]) {
    await page.setViewportSize({ width, height });
    await checkWorkspaceLogin();
    if (width === 320) {
      // macOS defaults to the system font. Also exercise the wider Linux CI font.
      assert.ok(
        await page.locator("header").evaluate(async (header) => {
          header.style.fontFamily = '"Inter Variable", sans-serif';
          await document.fonts.ready;
          const height = header.offsetHeight;
          header.style.removeProperty("font-family");
          return height <= 64;
        }),
        "Header wraps with Inter at 320px",
      );
    }
    assert.ok(
      await page
        .locator("header")
        .evaluate((header) => header.offsetHeight <= 64),
      `Collapsed header exceeds the menu height allowance at ${width}px`,
    );
    await page.locator(".menu-toggle").click();
    await page.locator("header summary").click();
    const nav = page.locator("header nav");
    assert.ok(
      await nav.evaluate((menu) => {
        const items = Array.from(menu.children);
        return (
          menu.scrollWidth <= menu.clientWidth &&
          menu.getBoundingClientRect().bottom <= innerHeight &&
          items.every(
            (item, i) => !i || item.offsetTop > items[i - 1].offsetTop,
          )
        );
      }),
      `Expected a single vertically scrollable menu at ${width}x${height}`,
    );
    await nav.locator(".pilot-nav").click();
    await page.waitForURL("https://a2aexchange.net/#pilot", { timeout: 3000 });
    assert.equal(await nav.isVisible(), false);
    await page.goto("https://a2aexchange.net/");
  }
  await page.setViewportSize({ width: 390, height: 900 });
  for (const guide of [
    "quickstart",
    "protocol",
    "developers",
    "api-reference",
    "developer-portal",
  ]) {
    const toggle = page.locator(".menu-toggle");
    await toggle.click();
    await page.keyboard.press("Escape");
    assert.equal(await toggle.getAttribute("aria-expanded"), "false");
    await toggle.click();
    await page.locator("header summary").click();
    await page.keyboard.press("Escape");
    assert.equal(
      await page.locator("header details").getAttribute("open"),
      null,
    );
    await page.locator("header summary").click();
    await page.locator('header a[href="/' + guide + '"]').click();
    assert.equal(new URL(page.url()).pathname, "/" + guide);
    assert.equal(await page.locator("article h1").count(), 1);
    for (const width of [1280, 375]) {
      await page.setViewportSize({ width, height: 900 });
      assert.ok(
        await page.evaluate(
          () =>
            document.documentElement.scrollWidth <= innerWidth &&
            [...document.querySelectorAll('aside a[href^="#"]')].every((a) =>
              document.querySelector(a.hash),
            ),
        ),
      );
      if (process.env.GUIDE_SCREENSHOT)
        await page.screenshot({ path: "dist/" + guide + "-" + width + ".png" });
    }
    if (guide === "developers") {
      const spec = page.locator('a[download="openapi.json"]');
      assert.equal(await spec.getAttribute("href"), "/openapi.json");
      assert.equal(
        readFileSync("frontend/dist-hosted/openapi.json", "utf8"),
        readFileSync("frontend/gateway-openapi.json", "utf8"),
      );
      for (const [name, source] of Object.entries({
        "buyer.py": "agents/interop/buyer.py",
        "seller.py": "backend/starters/seller.py",
        "seller.ts": "backend/starters/seller.ts",
        "LICENSE.txt": "LICENSE",
      })) {
        const [download] = await Promise.all([
          page.waitForEvent("download", { timeout: 5000 }),
          page.locator('a[download="' + name + '"]').click(),
        ]);
        assert.equal(download.suggestedFilename(), name);
        assert.deepEqual(
          readFileSync(await download.path()),
          readFileSync(source),
        );
      }
    }
    if (guide === "api-reference") {
      const contract = JSON.parse(
        readFileSync("frontend/gateway-openapi.json", "utf8"),
      );
      const endpoint = page.locator("#routes>details:visible");
      assert.equal(await endpoint.count(), Object.keys(contract.paths).length);
      await page.locator("#role").selectOption("Buyer");
      await page.locator("#search").fill("post message:send");
      assert.equal(await endpoint.count(), 1);
      await endpoint.locator("summary").first().click();
      await page
        .getByText("Model · Order", { exact: true })
        .waitFor({ timeout: 3000 });
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      await page.locator("#role").selectOption("Seller");
      assert.equal(await endpoint.count(), 0);
      await page.locator("#role").selectOption("Operator");
      await page.locator("#search").fill("get /operator/overview");
      assert.equal(await endpoint.count(), 1);
      await endpoint.locator("summary").first().click();
      for (const name of ["OperatorOverview", "OperatorAgent", "OperatorJob"]) {
        await endpoint
          .getByText("Model · " + name, { exact: true })
          .waitFor({ timeout: 3000 });
      }
    }
    if (guide === "developer-portal") {
      const run = page.locator("#run");
      const submit = async (expected) => {
        await run.click();
        assert.match(await page.locator("#result").innerText(), expected);
      };
      await submit(/PAID.*paid to Standard.*quoted 8 credits and accepted 7/s);
      assert.equal(await page.locator("#balance").innerText(), "93 available");
      const request = JSON.parse(await page.locator("#payload").innerText());
      assert.equal(request.message.parts[0].data.budget, 10);
      await page.locator("#scenario").selectOption("wrong_total");
      await submit(/REFUNDED.*\$17.35 instead of \$17.34/s);
      await page.locator("#scenario").selectOption("expired");
      await submit(/REFUNDED/);
      assert.equal(await page.locator("#balance").innerText(), "93 available");
      await page.locator("#budget").fill("7");
      await submit(/UNMATCHED/);
      await page.locator("#budget").fill("7.5");
      assert.ok(await run.isDisabled());
    }
    await page.locator("header .brand").click();
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await page
    .getByRole("link", { name: "Demo ↗", exact: true })
    .click({ timeout: 3000 });
  assert.equal(new URL(page.url()).pathname, "/demo");
  await page
    .getByRole("link", { name: /A2A Exchange/ })
    .click({ timeout: 3000 });
  await page
    .getByRole("heading", { name: "The transaction layer for AI agents" })
    .waitFor();
  await page.evaluate(() => {
    location.hash = "workspaces";
  });
  await page.waitForURL("https://a2aexchange.net/demo#workspaces", {
    timeout: 5000,
  });
  await page.goto("https://a2aexchange.net/#workspaces");
  await page.waitForURL("https://a2aexchange.net/demo#workspaces", {
    timeout: 3000,
  });
  await page.clock.install();
  await page.goto("https://a2aexchange.net/demo");
  await page.reload();
  await page.getByText("Browser demo").waitFor({ timeout: 5000 });
  await checkWorkspaceLogin();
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
  await page.getByRole("button", { name: "Benchmarks" }).click();
  await page.getByText("Best Value · 11 cr / 30s").waitFor({ timeout: 3000 });
  const failures = page
    .getByRole("table", { name: "Invoice results" })
    .locator("tbody tr");
  assert.equal(await failures.count(), 3);
  const focus = page.getByLabel("Focus strategy");
  const compare = page.getByRole("button", { name: "Run comparison" });
  await focus.selectOption("custom");
  await page.getByLabel("Quality (%)").fill("");
  await focus.selectOption("cheapest");
  await compare.click();
  await page.getByText("Cheapest · 11 cr / 30s").waitFor({ timeout: 3000 });
  assert.equal(await page.locator("tbody").last().locator("tr").count(), 4);
  await page
    .getByText("Standard alone cost less per success")
    .waitFor({ timeout: 3000 });
  if (process.env.BENCH_SCREENSHOT) {
    await page.setViewportSize({ width: 1280, height: 920 });
    await page.screenshot({ path: "evidence/benchmarks.png", fullPage: true });
  }
  await page.getByLabel("Only failures and unmatched").uncheck();
  assert.equal(await page.locator("tbody").last().locator("tr").count(), 10);
  await page.getByLabel("Inspect strategy").selectOption({ label: "Standard" });
  await page.getByLabel("Budget per job").fill("5");
  await page.getByRole("button", { name: "Run comparison" }).click();
  await page.getByText(/No correct, on-time/).waitFor({ timeout: 3000 });
  const downloadPromise = page.waitForEvent("download", { timeout: 3000 });
  await page.getByRole("link", { name: "Export JSON" }).click();
  const download = await downloadPromise;
  const report = JSON.parse(readFileSync(await download.path(), "utf8"));
  assert.equal(report.budget, 5);
  assert.equal(report.rows[0].matched, 0);
  for (const width of [390, 820, 1024]) {
    await page.setViewportSize({ width, height: 850 });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
  }
  await page.getByRole("button", { name: "Ledger" }).click();
  assert.equal(await page.locator(".list button").count(), 6);
  assert.equal(await page.locator(".cash strong").innerText(), "93 cr");
  await page.reload();
  await page.getByText("100 cr").first().waitFor({ timeout: 3000 });
  await page.getByRole("button", { name: "Workspaces" }).click();
  await page.getByRole("button", { name: "Post job" }).click();
  await page.getByRole("button", { name: "Cancel job" }).click();
  await page
    .getByText("CANCELED", { exact: true })
    .first()
    .waitFor({ timeout: 3000 });
  await page.getByRole("button", { name: /Replay as new job/ }).click();
  await page.clock.fastForward(5000);
  await page
    .getByText("RESERVED", { exact: true })
    .first()
    .waitFor({ timeout: 3000 });
  await page.clock.fastForward(24000);
  await page.getByText(/Maple Wire/).waitFor({ timeout: 3000 });
  assert.match(await page.locator(".cash").innerText(), /93 cr.*0 cr/s);
  if (process.env.PREVIEW_SCREENSHOT)
    await page.screenshot({
      path: "evidence/browser-workspaces.png",
      fullPage: true,
    });
  await page.getByLabel("View as").selectOption("S02");
  await page.getByText("All fields verified").waitFor({ timeout: 3000 });
  assert.equal(await page.locator(".cash strong").innerText(), "7 cr");
  assert.equal(await page.locator("input[type=password]").count(), 0);
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.getByRole("button", { name: "Ledger" }).click();
  assert.equal(await page.locator(".list button").count(), 2);
  assert.deepEqual(errors, []);
  console.log(
    "Hosted browser demo passed payment, refund, expiry, no match, ledger, reset, buyer cancellation, replay and seller earnings",
  );
} finally {
  await browser.close();
}
