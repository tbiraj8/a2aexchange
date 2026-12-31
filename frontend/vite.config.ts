import { readFileSync } from "node:fs";
import { defineConfig } from "vite";
function projectHome() {
  const run = JSON.parse(
    readFileSync(
      new URL("../evidence/benchmark.json", import.meta.url),
      "utf8",
    ),
  );
  const outcomes = ["PAID", "REFUNDED", "UNMATCHED"].map((key) => {
    const count = run.outcomes[key];
    if (!Number.isSafeInteger(count) || count < 0 || count > 10000)
      throw new Error("Invalid benchmark count");
    return { label: key.toLowerCase(), count };
  });
  const jobs = outcomes.reduce((total, row) => total + row.count, 0);
  const credits = Object.values<number>(run.accounts).reduce(
    (total, amount) => total + amount,
    0,
  );
  if (
    run.clock !== "controlled" ||
    !Number.isSafeInteger(run.workers) ||
    !Number.isSafeInteger(credits) ||
    credits !== 1000 ||
    jobs !== Object.keys(run.agreement_ms).length
  ) {
    throw new Error(
      "Unexpected settlement benchmark. Review the homepage before publishing.",
    );
  }
  return readFileSync(new URL("./home.html", import.meta.url), "utf8")
    .replace("{{jobs}}", String(jobs))
    .replace("{{workers}}", String(run.workers))
    .replace("{{credits}}", credits.toLocaleString("en-US"))
    .replace(
      "{{chart}}",
      outcomes
        .map(({ label, count }) =>
          ('<i class="' + label + '"></i>').repeat(count),
        )
        .join(""),
    )
    .replace(
      "{{outcomes}}",
      outcomes
        .map(
          ({ label, count }) =>
            '<li class="' + label + '">' + count + " " + label + "</li>",
        )
        .join(""),
    );
}

export default defineConfig(({ mode }) => ({
  envDir: false,
  build:
    mode === "hosted"
      ? {
          rollupOptions: {
            input: [
              "index.html",
              "demo.html",
              "quickstart.html",
              "protocol.html",
              "about.html",
              "security.html",
              "how-it-works.html",
              "benchmarks.html",
              "developers.html",
              "developer-portal.html",
              "api-reference.html",
            ],
          },
        }
      : {},
  plugins:
    mode === "hosted"
      ? [
          {
            name: "project-home",
            transformIndexHtml: {
              order: "pre",
              handler(html, ctx) {
                const page = ctx.path === "/index.html" ? projectHome() : html;
                if (!page.includes('<a href="/developers">Developers</a>'))
                  return page;
                return page
                  .replace(
                    "</nav>",
                    '</nav><a class="workspace-login" href="https://app.a2aexchange.net/" aria-label="Sign in to the private workspace" title="Invited users on approved networks">Sign in<span> to workspace</span></a>',
                  )
                  .replace(
                    '<a href="/developers">Developers</a>',
                    readFileSync(
                      new URL("./developer-menu.html", import.meta.url),
                      "utf8",
                    ),
                  )
                  .replace(
                    "</head>",
                    '<script type="module" src="/src/dev-menu.ts"></script></head>',
                  );
              },
            },
            generateBundle() {
              // Raw JSON views have no HTML icon link. Serve the same SVG at the fallback URL.
              this.emitFile({
                type: "asset",
                fileName: "favicon.ico",
                source: readFileSync(
                  new URL("./src/favicon.svg", import.meta.url),
                ),
              });
              this.emitFile({
                type: "asset",
                fileName: "openapi.json",
                source: readFileSync(
                  new URL("./gateway-openapi.json", import.meta.url),
                ),
              });
            },
          },
        ]
      : mode === "gateway"
        ? [
            {
              name: "gateway-entry",
              transformIndexHtml: {
                order: "pre",
                handler: (html: string) =>
                  html.replace("/src/main.tsx", "/src/Gateway.tsx"),
              },
            },
          ]
        : [],
  publicDir: false,
  define: {
    __DEMO_DOCS__:
      mode === "hosted"
        ? readFileSync(
            new URL("../tests/fixtures/invoices.json", import.meta.url),
            "utf8",
          )
        : "null",
  },
  server: {
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        rewrite: (path) => path.slice(4),
      },
    },
  },
}));
