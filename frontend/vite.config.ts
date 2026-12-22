import { readFileSync } from "node:fs";
import { defineConfig } from "vite";
export default defineConfig(({ mode }) => ({
  envDir: false,
  build:
    mode === "hosted"
      ? { rollupOptions: { input: ["index.html", "demo.html"] } }
      : {},
  plugins:
    mode === "hosted"
      ? [
          {
            name: "project-home",
            transformIndexHtml: {
              order: "pre",
              handler: (html, ctx) =>
                ctx.path === "/index.html"
                  ? readFileSync(
                      new URL("./home.html", import.meta.url),
                      "utf8",
                    )
                  : html,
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
