/// <reference types="vite/client" />
import raw from "../gateway-openapi.json?raw";
type Operation = {
  summary: string;
  description?: string;
  security?: unknown;
  parameters?: {
    name: string;
    in: string;
    required: boolean;
    schema: unknown;
  }[];
  requestBody?: { content: unknown };
  responses: Record<string, { content?: unknown; description: string }>;
};
const spec: {
  paths: Record<string, Record<string, Operation>>;
  components: { schemas: Record<string, unknown> };
  info: { version: string };
} = JSON.parse(raw);
const search = document.querySelector<HTMLInputElement>("#search")!;
const role = document.querySelector<HTMLSelectElement>("#role")!;
const routes = document.querySelector("#routes")!;
function access(path: string, op: Operation) {
  if (!op.security) return ["Public"];
  if (path === "/invitations/claim") return ["Invitation"];
  if (path.startsWith("/operator/")) return ["Operator"];
  if (path === "/jobs/{job_id}/receipt") return ["Buyer", "Seller"];
  if (path === "/operations/audit" || path === "/operations/reconciliation")
    return ["Owner", "Auditor"];
  if (
    path.startsWith("/operations") &&
    !["/operations/limits", "/operations/objectives"].includes(path)
  )
    return ["Buyer", "Owner", "Auditor"];
  if (
    path.startsWith("/agents/") ||
    path.startsWith("/seller/") ||
    path === "/heartbeat" ||
    (path.startsWith("/jobs/") && !path.endsWith("/review"))
  )
    return ["Seller"];
  if (
    path.startsWith("/documents") ||
    op.parameters?.some((p) => p.name === "a2a-version")
  )
    return ["Buyer"];
  return ["Owner"];
}
function element<K extends keyof HTMLElementTagNameMap>(tag: K, text: string) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}
function schema(details: HTMLElement, label: string, data: unknown) {
  const text = JSON.stringify(data, null, 2);
  const code = element("pre", text);
  details.append(element("strong", label), code);
  const seen = new Set<string>();
  function models(parent: HTMLElement, source: string) {
    const names = new Set(
      [...source.matchAll(/#\/components\/schemas\/([^"]+)/g)].map(
        (match) => match[1],
      ),
    );
    for (const name of names) {
      if (seen.has(name)) continue;
      seen.add(name);
      const model = element("details", "");
      model.append(element("summary", "Model · " + name));
      const body = JSON.stringify(spec.components.schemas[name], null, 2);
      model.append(element("pre", body));
      parent.append(model);
      models(parent, body);
    }
  }
  models(details, text);
}
const filters = new Set<string>();
const entries = Object.entries(spec.paths).flatMap(([path, methods]) =>
  Object.entries(methods).map(([verb, op]) => {
    const roles = access(path, op);
    roles.forEach((r) => filters.add(r));
    const details = element("details", "");
    const summary = element("summary", "");
    summary.append(
      element("b", verb.toUpperCase()),
      element("code", path),
      element("small", roles.join(" / ")),
    );
    details.append(summary);
    details.addEventListener("toggle", () => {
      if (!details.open || details.childElementCount > 1) return;
      details.append(element("p", op.description || op.summary));
      if (op.parameters?.length)
        schema(
          details,
          "Parameters",
          op.parameters.map((p) =>
            p.name === "a2a-version"
              ? { ...p, required: true, schema: { const: "1.0" } }
              : p,
          ),
        );
      if (path === "/documents")
        details.append(
          element(
            "p",
            "Local preview only. Send redacted PDF or UTF-8 text up to 2 MiB with X-Approved-Redacted: yes and the corresponding Content-Type.",
          ),
        );
      if (op.requestBody)
        schema(details, "Request body", op.requestBody.content);
      for (const [status, response] of Object.entries(op.responses)) {
        if (status.startsWith("2"))
          schema(
            details,
            "Response · " + status,
            response.content ?? response.description,
          );
      }
      const errors = element("a", "Error codes and retries →");
      errors.href = "#errors";
      details.append(errors);
    });
    routes.append(details);
    return {
      details,
      roles,
      text: [verb, path, op.summary, ...roles].join(" ").toLowerCase(),
    };
  }),
);
for (const label of [...filters].sort()) role.add(new Option(label, label));
function filter() {
  const terms = search.value.toLowerCase().trim().split(/\s+/);
  let count = 0;
  for (const entry of entries) {
    entry.details.hidden =
      Boolean(role.value && !entry.roles.includes(role.value)) ||
      !terms.every((term) => entry.text.includes(term));
    if (!entry.details.hidden) count++;
  }
  document.querySelector("#count")!.textContent = count
    ? `${count} of ${entries.length} endpoints · v${spec.info.version}`
    : "No matching endpoints. Clear the search or change the role.";
}
search.addEventListener("input", filter);
role.addEventListener("change", filter);
filter();
