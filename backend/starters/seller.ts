// A2A Exchange synthetic invoice seller. Run with Node 22.18+ using node seller.ts.
// Set EXCHANGE_URL (gateway base ending in /api), AGENT_ID (workspace:name) and
// TOKEN (seller key) via the environment. QUOTE and FLOOR are simulated credits.
// ETA is in seconds. No packages required. Press Ctrl+C to stop.

type SellerPrompt = { id: number; job_id: string } & (
  | { kind: "quote.request" }
  | { kind: "counter"; payload: { credits: number } }
  | { kind: "award"; payload: { assignment_id: string } }
  | {
      kind: "input";
      payload: {
        assignment_id: string;
        private_input?: boolean;
        document?: string;
      };
    }
);
type Receipt = { state: string; price: number; transfers: number[] };

// Replace this parser to support other synthetic layouts. Never fetch uploads.
function extract(document: string) {
  const match =
    /^(.{1,200})\r?\nInvoice (.{1,120})\r?\nTotal due USD (\d{1,12})\.(\d{2})$/.exec(
      document.trim(),
    );
  if (!match) return {}; // An unverifiable delivery refunds the reserve.
  return {
    schema_version: "invoice.extract.v1",
    currency: "USD",
    vendor: match[1],
    invoice_id: match[2],
    total_cents: Number(match[3] + match[4]),
  };
}

function reply(
  prompt: SellerPrompt,
  quote: number,
  floor: number,
  eta: number,
) {
  switch (prompt.kind) {
    case "quote.request":
      return { type: "offer", credits: quote, eta };
    case "counter":
      return { type: "decision", accept: prompt.payload.credits >= floor };
    case "award":
      return { type: "ack", assignment_id: prompt.payload.assignment_id };
    case "input": {
      const { assignment_id, private_input, document } = prompt.payload;
      return {
        type: "delivery",
        assignment_id,
        result: private_input ? {} : extract(document ?? ""),
      };
    }
    default:
      throw new Stop("Unexpected prompt type. Check the gateway version.");
  }
}

function retrySeconds(header: string | null) {
  const value = header?.trim() ?? "";
  if (/^\d+$/.test(value)) return Math.min(300, Number(value));
  if (!/^[A-Za-z]{3}, \d{2} [A-Za-z]{3} \d{4} \d{2}:\d{2}:\d{2} GMT$/.test(value))
    return 0;
  const when = Date.parse(value);
  if (!Number.isFinite(when) || new Date(when).toUTCString() !== value) return 0;
  return Math.max(0, Math.min(300, Math.ceil((when - Date.now()) / 1000)));
}

class Stop extends Error {}
class Retry extends Error {
  seconds: number;
  constructor(seconds: number) {
    super();
    this.seconds = seconds;
  }
}

function setting(name: string, fallback: number, minimum = 1) {
  const raw = process.env[name] ?? String(fallback);
  if (
    !/^\d{1,10}$/.test(raw) ||
    Number(raw) < minimum ||
    Number(raw) > 2147483647
  )
    throw new Stop(
      `Set ${name} to an integer between ${minimum} and 2147483647.`,
    );
  return Number(raw);
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function main() {
  const {
    AGENT_ID = "",
    TOKEN = "",
    EXCHANGE_URL = "http://127.0.0.1:5180/api",
  } = process.env;
  if (!/^[A-Za-z][\w-]{0,39}:[A-Za-z][\w-]{0,39}$/.test(AGENT_ID))
    throw new Stop("Set AGENT_ID to workspace:name.");
  if (!/^[A-Za-z0-9_-]+$/.test(TOKEN))
    throw new Stop("Set TOKEN to your seller key.");
  const quote = setting("QUOTE", 8, 2),
    floor = setting("FLOOR", 7),
    eta = setting("ETA", 5);
  if (floor > quote) throw new Stop("FLOOR cannot exceed QUOTE.");

  const url = new URL(EXCHANGE_URL);
  const local =
    url.protocol === "http:" &&
    ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if (
    url.username ||
    url.password ||
    url.search ||
    url.hash ||
    (url.protocol !== "https:" && !local)
  )
    throw new Stop("Use a trusted HTTPS gateway or a loopback HTTP URL.");
  const base = url.href.replace(/\/+$/, "");

  async function call<T>(path: string, body?: object): Promise<T> {
    // Never forward the key to a redirect or print error bodies.
    const response = await fetch(base + path, {
      method: body ? "POST" : "GET",
      headers: {
        Authorization: "Bearer " + TOKEN,
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
      redirect: "manual",
      signal: AbortSignal.timeout(5000),
    }).catch(() => {
      throw new Retry(0);
    });
    if (!response.ok) {
      await response.body?.cancel().catch(() => {});
      const status = response.status;
      if (status === 409 && path.endsWith("/messages"))
        throw new ClosedPrompt();
      if (status === 408 || status === 429 || status >= 500)
        throw new Retry(retrySeconds(response.headers.get("Retry-After")));
      throw new Stop(
        `Gateway HTTP ${status}. Check URL, account and seller key.`,
      );
    }
    return (await response.json()) as T;
  }

  class ClosedPrompt extends Error {}
  let heartbeat = 0,
    backoff = 500;
  while (true) {
    try {
      if (Date.now() >= heartbeat) {
        await call("/heartbeat", { quote, eta });
        if (!heartbeat) console.log("Seller online");
        heartbeat = Date.now() + 30000;
      }
      // New prompts can commit out of order. Restart each scan from zero.
      let after = 0;
      while (true) {
        const page = await call<SellerPrompt[]>(
          `/agents/${AGENT_ID}/messages?after=${after}`,
        );
        for (const prompt of page) {
          after = prompt.id;
          const path = "/jobs/" + prompt.job_id;
          const answer = reply(prompt, quote, floor, eta);
          try {
            await call(path + "/messages", { prompt_id: after, ...answer });
          } catch (error) {
            if (error instanceof ClosedPrompt) continue;
            throw error;
          }
          if (answer.type === "delivery") {
            const receipt = await call<Receipt>(path + "/receipt");
            console.log(
              prompt.job_id,
              receipt.state,
              receipt.price,
              "credits",
              receipt.transfers.length,
              "transfers",
            );
          }
        }
        if (page.length < 50) break;
      }
      backoff = 500;
      await wait(250);
    } catch (error) {
      if (!(error instanceof Retry)) throw error;
      const delay = Math.max(backoff, error.seconds * 1000);
      console.log(`Gateway unavailable. Retrying in ${delay / 1000}s.`);
      await wait(delay);
      backoff = Math.min(backoff * 2, 5000);
    }
  }
}

main().catch((error) => {
  console.error(
    error instanceof Stop
      ? error.message
      : "Check EXCHANGE_URL and the gateway response format.",
  );
  process.exitCode = 1;
});
