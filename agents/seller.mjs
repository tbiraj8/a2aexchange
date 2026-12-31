// Independently implemented seller using Node's built-in HTTP client.
import { setTimeout as wait } from "node:timers/promises";
const {
  TOKEN,
  AGENT_ID,
  EXCHANGE_URL = "http://127.0.0.1:5180/api",
} = process.env;
if (!TOKEN || !AGENT_ID) throw Error("Set TOKEN and AGENT_ID");
const quote = Number(process.env.QUOTE ?? 8),
  eta = Number(process.env.ETA ?? 5),
  floor = Number(process.env.FLOOR ?? 7);
function request(path, body, signal = AbortSignal.timeout(5000)) {
  return fetch(EXCHANGE_URL + path, {
    method: body ? "POST" : "GET",
    headers: {
      Authorization: "Bearer " + TOKEN,
      "Content-Type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
    signal,
    redirect: "error",
  });
}
async function call(path, body) {
  const r = await request(path, body);
  if (r.status === 409) return null;
  if (!r.ok) throw Error("HTTP " + r.status);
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
  throw Error("HTTP " + r.status);
}
function respond({ kind, payload }) {
  const assignment_id = payload.assignment_id;
  if (kind === "quote.request") return { type: "offer", credits: quote, eta };
  if (kind === "counter")
    return { type: "decision", accept: payload.credits >= floor };
  if (kind === "award") return { type: "ack", assignment_id };
  if (kind !== "input") throw Error("Unsupported message");
  const match = /^(.{1,200})\nInvoice (.{1,120})\nTotal due USD (\d{1,12})\.(\d{2})$/.exec(
    payload.document,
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
          if (!response.ok) {
            response.body?.cancel().catch(() => {});
            throw Error("Input unavailable");
          }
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
    delay = Math.min(delay * 2, 5000);
  }
  await wait(delay);
}
