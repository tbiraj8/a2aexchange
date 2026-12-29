import type { Bid, Job, Snapshot } from "./main";

declare const __DEMO_DOCS__: Record<string, string> | null;
export const browserDemo =
  typeof __DEMO_DOCS__ !== "undefined" && __DEMO_DOCS__ !== null;
const documents: Record<string, string> =
  typeof __DEMO_DOCS__ !== "undefined" && __DEMO_DOCS__ !== null
    ? __DEMO_DOCS__
    : {};

export function parseUsdCents(amount: string): number {
  const match = amount.trim().match(/^Total due USD (\d+)(?:\.(\d{1,2}))?$/);
  if (!match) throw new Error(`Invalid invoice total: ${amount}`);
  return Number(match[1]) * 100 + Number((match[2] ?? "").padEnd(2, "0"));
}
type Request = Pick<
  Job,
  "budget" | "invoice_id" | "scenario" | "deadline_seconds"
> & { request_id: string };
const sellers: Bid[] = [
  { id: "S01", name: "Budget", quote: 6, eta: 45 },
  { id: "S02", name: "Standard", quote: 8, eta: 20 },
  { id: "S03", name: "Priority", quote: 11, eta: 8 },
];
const state: Snapshot = {
  jobs: [],
  ledger: [],
  events: [],
  sellers,
  accounts: [
    { id: "buyer", credits: 100 },
    ...sellers.map(({ id }) => ({ id, credits: 0 })),
  ],
};
const requests = new Map<string, Job>();
let seq = 0;
function entry(job: Job, time: number) {
  return { job_id: job.id, id: ++seq, at: new Date(time).toISOString() };
}
function event(job: Job, time: number, message: string) {
  state.events.unshift({ ...entry(job, time), message });
}
function transfer(job: Job, time: number, source: string, destination: string) {
  const amount = job.price;
  for (const account of state.accounts) {
    if (account.id === source) account.credits -= amount;
    if (account.id === destination) account.credits += amount;
  }
  state.ledger.unshift({ ...entry(job, time), source, destination, amount });
}
function match(job: Job, time: number) {
  const remaining =
    (Date.parse(job.created_at) + job.deadline_seconds * 1000 - time) / 1000;
  let winner: Bid | undefined;
  for (const bid of job.bids) {
    const reasons = [];
    if (bid.eta > remaining) reasons.push("Exceeds time left");
    if (bid.quote > job.budget) reasons.push("Over budget");
    bid.reason = reasons.join(" · ") || "Eligible";
    if (!reasons.length && !winner) winner = bid;
  }
  if (!winner || state.accounts[0].credits < winner.quote - 1) {
    job.state = winner ? "UNFUNDED" : "UNMATCHED";
    job.reason = winner ? "Insufficient buyer credits" : "No acceptable offer";
    job.next_action = "";
    event(job, time, job.reason);
    return;
  }
  const price = winner.quote - 1;
  winner.counter = price;
  winner.reason = "Accepted " + price + " · floor " + price;
  job.price = job.reserved = price;
  job.seller = winner.id;
  job.state = "RESERVED";
  job.next_action = new Date(
    time + 1000 * (job.scenario === "expired" ? remaining : winner.eta),
  ).toISOString();
  transfer(job, time, "buyer", "reserve/" + job.id);
  event(job, time, winner.name + " accepted · " + price + " credits reserved");
}
function settle(job: Job, time: number) {
  const [vendor, invoice, amount] = documents[job.invoice_id].split("\n");
  const cents = parseUsdCents(amount);
  const expired =
    job.scenario === "expired" ||
    time >= Date.parse(job.created_at) + job.deadline_seconds * 1000;
  const wrong = job.scenario === "wrong_total";
  job.delivery = expired
    ? []
    : [
        { field: "vendor", expected: vendor, actual: vendor, ok: true },
        {
          field: "invoice_id",
          expected: invoice.slice(8),
          actual: invoice.slice(8),
          ok: true,
        },
        {
          field: "total_cents",
          expected: cents,
          actual: cents + Number(wrong),
          ok: !wrong,
        },
      ];
  const paid = !expired && !wrong;
  job.state = paid ? "PAID" : "REFUNDED";
  job.reason = expired
    ? "Delivery expired"
    : wrong
      ? "Field mismatch"
      : "All fields verified";
  job.reserved = 0;
  job.next_action = "";
  transfer(job, time, "reserve/" + job.id, paid ? job.seller : "buyer");
  event(
    job,
    time,
    job.reason + " · " + job.price + " credits " + job.state.toLowerCase(),
  );
}

// Process simulated times in order even when a background tab pauses its timers.
function advance(now: number) {
  while (true) {
    const due = state.jobs
      .filter((j) => j.next_action && Date.parse(j.next_action) <= now)
      .sort((a, b) => Date.parse(a.next_action) - Date.parse(b.next_action))[0];
    if (!due) return;
    const at = Date.parse(due.next_action);
    if (due.state === "OPEN") match(due, at);
    else settle(due, at);
  }
}
export function simulate(path: string, body?: object, quoteDelay = 1000) {
  const now = Date.now();
  advance(now);
  if (path === "invoices")
    return Object.entries(documents).map(([id, document]) => ({
      id,
      document,
    }));
  if (path === "snapshot") return structuredClone(state);
  if (path === "cancel") {
    const job = state.jobs.find((j) => j.id === (body as { id: string }).id);
    if (!job || job.state !== "OPEN") throw Error("409");
    job.state = "CANCELED";
    job.next_action = "";
    job.reason = "Canceled before reservation";
    event(job, now, job.reason);
    return job;
  }
  if (path !== "jobs" || !body) throw Error("Unsupported demo action");
  const order = body as Request;
  const earlier = requests.get(order.request_id);
  if (earlier) {
    const keys = [
      "invoice_id",
      "budget",
      "deadline_seconds",
      "scenario",
    ] as const;
    if (keys.some((k) => earlier[k] !== order[k]))
      throw new Error("Request ID already used with different inputs");
    return earlier;
  }
  const job: Job = {
    ...order,
    id: crypto.randomUUID(),
    state: "OPEN",
    created_at: new Date(now).toISOString(),
    next_action: new Date(
      now + (order.deadline_seconds > 10 ? quoteDelay : 0),
    ).toISOString(),
    seller: "",
    price: 0,
    reserved: 0,
    delivery: [],
    reason: "",
    bids: sellers.map((s) => ({ ...s, reason: "Reviewing" })),
  };
  requests.set(order.request_id, job);
  state.jobs.unshift(job);
  event(job, now, "Invoice extraction requested");
  for (const b of sellers)
    event(
      job,
      now,
      b.name + " quoted " + b.quote + " credits · " + b.eta + "s",
    );
  return job;
}

// The developer portal runs in its own tab and skips the animated waiting period.
export function runExample(order: Request) {
  const job = simulate("jobs", order) as Job;
  advance(Date.parse(job.created_at) + 1000 * job.deadline_seconds);
  return { job, available: state.accounts[0].credits };
}
