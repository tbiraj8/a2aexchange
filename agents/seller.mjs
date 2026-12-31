// Independently implemented seller using Node's built-in HTTP client.
import { setTimeout as wait } from "node:timers/promises";
const {
  TOKEN,
  AGENT_ID,
  EXCHANGE_URL = "http://127.0.0.1:5180/api",
} = process.env;
if (!TOKEN || !/^[A-Za-z][\w-]{0,39}:[A-Za-z][\w-]{0,39}$/.test(AGENT_ID ?? ""))
  throw Error("Set TOKEN and AGENT_ID (workspace:name)");
const url = URL.parse(EXCHANGE_URL);
if (!url || url.username || url.password || url.search || url.hash ||
    !(url.protocol === "https:" ||
      (url.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)) ||
      (process.env.COMPOSE_GATEWAY === "1" && url.href === "http://gateway:8000/api")))
  throw Error("Use a trusted HTTPS gateway or loopback HTTP");
const base = url.href.replace(/\/+$/, "");
function retrySeconds(header) {
  const value = header?.trim() ?? "";
  if (/^\d+$/.test(value)) return Math.min(300, Number(value));
  if (!/^[A-Za-z]{3}, \d{2} [A-Za-z]{3} \d{4} \d{2}:\d{2}:\d{2} GMT$/.test(value))
    return 0;
  const when = Date.parse(value);
  if (!Number.isFinite(when) || new Date(when).toUTCString() !== value) return 0;
  return Math.max(0, Math.min(300, Math.ceil((when - Date.now()) / 1000)));
}

class Stop extends Error {}

function failure(response) {
  response.body?.cancel().catch(() => {});
  const { status } = response;
  if (status !== 408 && status !== 429 && status < 500)
    return new Stop("HTTP " + status + ". Check the gateway, account and key.");
  const error = Error("HTTP " + status);
  error.retryMs = retrySeconds(response.headers.get("Retry-After")) * 1000;
  return error;
}

const quote = Number(process.env.QUOTE ?? 8),
  eta = Number(process.env.ETA ?? 5),
  floor = Number(process.env.FLOOR ?? 7);
function request(path, body, signal = AbortSignal.timeout(5000)) {
  return fetch(base + path, {
    method: body ? "POST" : "GET",
    headers: {
      Authorization: "Bearer " + TOKEN,
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    signal,
    redirect: "manual",
  });
}
async function call(path, body) {
  const r = await request(path, body);
  if (r.status === 409 && body && path.endsWith("/messages")) {
    r.body?.cancel().catch(() => {});
    return null;
  }
  if (!r.ok) throw failure(r);
  return r.json();
}
async function reportProcessing(path, assignment_id) {
  // Progress is optional. Bound the wait independently of fetch cancellation.
  const controller = new AbortController();
  let timer;
  const deadline = new Promise((resolve) => {
    timer = setTimeout(() => {
      resolve(null);
      controller.abort();
    }, 500);
  });
  let r;
  try {
    r = await Promise.race([
      request(path + "/processing", { assignment_id }, controller.signal),
      deadline,
    ]);
    if (!r) return true;
  } catch (error) {
    if (error instanceof TypeError || controller.signal.aborted) return true;
    throw error;
  } finally {
    clearTimeout(timer);
  }
  r.body?.cancel().catch(() => {});
  if (r.status === 404 || r.status === 409) return false;
  if (r.ok || r.status === 408 || r.status === 429 || r.status >= 500) return true;
  throw new Stop("HTTP " + r.status);
}
function respond({ kind, payload }) {
  const assignment_id = payload.assignment_id;
  if (kind === "quote.request") return { type: "offer", credits: quote, eta };
  if (kind === "counter")
    return { type: "decision", accept: payload.credits >= floor };
  if (kind === "award") return { type: "ack", assignment_id };
  if (kind !== "input") throw Error("Unsupported message");
  const match = /^(.{1,200})\r?\nInvoice (.{1,120})\r?\nTotal due USD (\d{1,12})\.(\d{2})$/.exec(
    (payload.document ?? "").trim(),
  );
  return {
    type: "delivery",
    assignment_id,
    result: match
      ? {
          currency: "USD",
          schema_version: "invoice.extract.v1",
          vendor: match[1],
          invoice_id: match[2],
          total_cents: Number(match[3] + match[4]),
        }
      : {},
  };
}
let heartbeat = 0,
  delay = 250;
while (true) {
  try {
    if (Date.now() >= heartbeat) {
      await call("/heartbeat", { quote, eta });
      heartbeat = Date.now() + 30000;
    }
    let after = 0;
    while (true) {
      const page = await call(
        "/agents/" + AGENT_ID + "/messages?after=" + after,
      );
      const start = after;
      for (const p of page) {
        if (p.id <= after) continue;
        after = p.id;
        const path = "/jobs/" + p.job_id;
        if (p.kind === "input" && p.payload.report_processing) {
          if (!(await reportProcessing(path, p.payload.assignment_id))) continue;
        }
        if (p.kind === "input" && p.payload.private_input) {
          const response = await request(path + "/input/" + p.payload.assignment_id, null);
          if (response.status === 404) {
            response.body?.cancel().catch(() => {});
            continue;
          }
          if (!response.ok) throw failure(response);
          p.payload.document = (await response.json()).document;
        }
        const reply = { prompt_id: p.id, ...respond(p) };
        const ack = await call(path + "/messages", reply);
        if (ack && reply.type === "ack" && process.env.EXIT_AFTER_ACK === "1")
          process.exit(0);
        if (ack && reply.type === "delivery") {
          const first = await call(path + "/receipt");
          if (process.env.CHECK_REPLAY === "1") {
            await call(path + "/messages", reply);
            const again = await call(path + "/receipt");
            if (
              JSON.stringify(first) !== JSON.stringify(again) ||
              again.transfers.length !== (again.state === "RESERVED" && again.review_until ? 1 : 2)
            )
              throw Error("Replay failed");
          }
          console.log(first.id, first.state, first.transfers.length);
        }
      }
      if (page.length < 50 || start === after) break;
    }
    delay = 250;
  } catch (e) {
    console.error(e.message);
    if (e instanceof Stop) {
      process.exitCode = 1;
      break;
    }
    delay = Math.max(e.retryMs ?? 0, Math.min(delay * 2, 5000));
  }
  await wait(delay);
}
