import { mountAppearance } from "./theme";
import WorkspacePreview from "./WorkspacePreview";
import { browserDemo, simulate } from "./browser-demo";
import { createLookupTracker } from "./job-lookup";
import { useState, useEffect, useRef, FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowRight,
  ArrowLeftRight,
  History,
  Layers,
  Users,
  Wallet,
  FileText,
  Activity,
  ShieldCheck,
  Timer,
  Coins,
  BookOpen,
  ChartColumn,
  CheckCircle2,
  XCircle,
  LockKeyhole,
  Radio,
} from "lucide-react";
import "@fontsource-variable/inter";
import "./style.css";
import Benchmarks from "./Benchmarks";

export type Bid = {
  id: string;
  name: string;
  quote: number;
  eta: number;
  reason?: string;
  counter?: number;
};
type Check = {
  field: string;
  ok: boolean;
  expected: string | number;
  actual: string | number;
};
export type Job = {
  id: string;
  state: string;
  scenario: string;
  budget: number;
  deadline_seconds: number;
  invoice_id: string;
  created_at: string;
  bids: Bid[];
  seller: string;
  reason: string;
  reserved: number;
  delivery: Check[];
  price: number;
  next_action: string;
};
type Entry = { id: number; job_id: string; at: string };
export type Snapshot = {
  accounts: { id: string; credits: number }[];
  sellers: Bid[];
  jobs: Job[];
  reserved_total?: number;
  ledger: (Entry & { amount: number; source: string; destination: string })[];
  events: (Entry & { message: string })[];
};
type Invoice = { id: string; document: string };
const clock = (s: string) => new Date(s).toLocaleTimeString("en-GB");
const pretty = (s: string) => s[0] + s.slice(1).toLowerCase();
const names: Record<string, string> = {
  buyer: "Buyer",
  S01: "Budget",
  S02: "Standard",
  S03: "Priority",
};
const label = (s: string) => names[s] || "Reserve";
const scenarios: Record<string, string> = {
  correct: "Correct delivery",
  wrong_total: "Wrong total",
  expired: "Expired delivery",
};
const pages = [
  "Marketplace",
  "Job history",
  "Ledger",
  "Benchmarks",
  "Workspaces",
];
async function api(path: string, body?: object) {
  if (browserDemo) return simulate(path, body);
  const res = await fetch(
    "/api/" + path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  if (!res.ok) throw Error("Request failed (" + res.status + ")");
  return res.json();
}
function Bot({ id }: { id: string }) {
  const color = (
    {
      S01: "#49d7b0",
      S02: "#a797ff",
      S03: "#ffab62",
      buyer: "#7eaaff",
    } as Record<string, string>
  )[id];
  return (
    <svg viewBox="0 0 56 56" width="48" className="bot" aria-hidden="true">
      <rect width="56" height="56" rx="16" fill={color} opacity=".19" />
      <g stroke="#252439" strokeWidth="2.2" strokeLinejoin="round" fill={color}>
        {id === "S01" ? (
          <path d="M18 21L12 10L25 17M38 21L44 10L31 17" />
        ) : id === "S03" ? (
          <path d="M18 18L23 8L28 15L34 8L38 20" />
        ) : (
          <>
            <path d="M28 17V9" />
            <circle cx="28" cy="9" r="3" />
          </>
        )}
        <rect x="8" y="24" width="40" height="11" rx="4" />
        <rect x="12" y="16" width="32" height="27" rx={id === "S02" ? 12 : 7} />
        <rect x="16" y="22" width="24" height="13" rx="6" fill="#252439" />
        <path
          stroke="white"
          strokeLinecap="round"
          strokeWidth="3"
          d="M23 27v3m10-3v3"
        />
        <path d="M25 39h6" />
      </g>
    </svg>
  );
}
function Status({ state }: { state: string }) {
  return <span className={"status " + state}>{pretty(state)}</span>;
}
function App() {
  const [data, setData] = useState<Snapshot>({
    jobs: [],
    accounts: [],
    events: [],
    ledger: [],
    sellers: [],
  });
  const [docs, setDocs] = useState<Invoice[]>([]);
  const [page, setPage] = useState(
      browserDemo && location.hash === "#workspaces" ? 4 : 0,
    ),
    [selected, select] = useState(""),
    [fetchedJob, setFetchedJob] = useState<Job | null>(null),
    [invoice, setInvoice] = useState("demo-01");
  const [budget, setBudget] = useState("10"),
    [deadline, setDeadline] = useState("30"),
    [scenario, setScenario] = useState("correct");
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [online, setOnline] = useState(false);
  const [now, setNow] = useState(Date.now());
  const pending = useRef({ body: "", id: "" }),
    seq = useRef(0),
    trackerRef = useRef<ReturnType<typeof createLookupTracker> | null>(null);
  if (!trackerRef.current) trackerRef.current = createLookupTracker();
  const tracker = trackerRef.current;
  function navigate(index: number) {
    if (browserDemo)
      history.replaceState(
        null,
        "",
        index === 4 ? "#workspaces" : location.pathname,
      );
    setPage(index);
  }
  const job =
    data.jobs.find((j) => j.id === selected) ??
    (fetchedJob?.id === selected ? fetchedJob : undefined) ??
    data.jobs[0];
  const active = !!job?.next_action;
  const reserved =
    data.reserved_total ?? data.jobs.reduce((n, j) => n + j.reserved, 0);
  const balance = (id: string) =>
    data.accounts.find((a) => a.id === id)?.credits ?? 0;
  async function refresh() {
    const request = ++seq.current;
    try {
      const value = await api("snapshot");
      if (request === seq.current) {
        setData(value);
        setOnline(true);
        const current = tracker.selectedId;
        if (current && value.jobs.some((j: Job) => j.id === current)) {
          setFetchedJob(null);
        } else if (current && !browserDemo) {
          const poll = tracker.beginPoll(current);
          try {
            const latest = await api("jobs/" + current);
            if (tracker.shouldApplyPoll(poll)) {
              setFetchedJob(latest);
            }
          } catch {
            // Keep existing job view visible while offline; next poll retries.
          }
        }
      }
    } catch {
      if (request === seq.current) setOnline(false);
    }
  }
  useEffect(() => {
    refresh();
    const timer = setInterval(
      () => {
        refresh();
      },
      browserDemo ? 500 : 3000,
    );
    const ticker = setInterval(() => setNow(Date.now()), 500);
    return () => {
      clearInterval(timer);
      clearInterval(ticker);
    };
  }, []);
  useEffect(() => {
    if (online && !docs.length)
      api("invoices")
        .then(setDocs)
        .catch(() => setOnline(false));
  }, [online]);
  useEffect(() => {
    if (!active || browserDemo) return;
    const stream = new EventSource("/api/jobs/" + job.id + "/events");
    stream.onmessage = () => refresh();
    stream.addEventListener("closed", () => {
      stream.close();
      refresh();
    });
    return () => stream.close();
  }, [job?.id, active]);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const payload = {
        invoice_id: invoice,
        budget: +budget,
        deadline_seconds: +deadline,
        scenario,
      };
      const body = JSON.stringify(payload);
      if (pending.current.body !== body)
        pending.current = { body, id: crypto.randomUUID() };
      const result = await api("jobs", {
        ...payload,
        request_id: pending.current.id,
      });
      pending.current.body = "";
      tracker.select(result.id);
      setFetchedJob(null);
      select(result.id);
      await refresh();
    } catch {
      setError("Could not confirm this job. Retry with the same inputs.");
    } finally {
      setBusy(false);
    }
  }
  function open(j: Job) {
    tracker.select(j.id);
    setFetchedJob(j);
    select(j.id);
    setError("");
    setInvoice(j.invoice_id);
    setBudget(String(j.budget));
    setDeadline(String(j.deadline_seconds));
    setScenario(j.scenario);
    navigate(0);
    window.scrollTo(0, 0);
  }
  const source = docs.find((d) => d.id === invoice)?.document.split("\n") ?? [];
  const entries = data.events.filter((e) => e.job_id === job?.id);
  const seconds = active
    ? Math.max(0, Math.round((Date.parse(job.next_action) - now) / 1000))
    : 0;
  return (
    <>
      <header>
        <div className="bar wrap">
          <a className="brand" href="/">
            <i>
              <ArrowLeftRight size={22} />
            </i>
            A2A Exchange
          </a>
          <nav>
            {[
              Layers,
              History,
              BookOpen,
              ChartColumn,
              ...(browserDemo ? [Users] : []),
            ].map((Icon, i) => (
              <button
                key={i}
                className={page === i ? "on" : ""}
                onClick={() => navigate(i)}
              >
                <Icon />
                {pages[i]}
              </button>
            ))}
          </nav>
          <div className={"live " + (online ? "" : "off")}>
            <b />
            {browserDemo
              ? "Browser demo"
              : online
                ? "Connected"
                : "Reconnecting"}
          </div>
          {browserDemo && (
            <a
              className="workspace-login"
              href="https://app.a2aexchange.net/"
              aria-label="Sign in to the private workspace"
              title="Invited users on approved networks"
            >
              Sign in
            </a>
          )}
          <span ref={mountAppearance} />
        </div>
      </header>
      <main className="wrap">
        {page === 4 ? (
          <WorkspacePreview snapshot={data} onExit={() => navigate(0)} />
        ) : page === 3 ? (
          <>
            <div className="title">
              <div>
                <h1>Benchmarks</h1>
                <p>
                  Compare routing with each provider on the same synthetic
                  invoices.
                </p>
              </div>
            </div>
            <Benchmarks />
          </>
        ) : (
          <>
            <div className="title">
              <div>
                <h1>{["Invoice marketplace", ...pages.slice(1)][page]}</h1>
                <p>
                  {
                    [
                      "Post an extraction job and watch three seller agents compete.",
                      "Select a job to inspect its bids, delivery and settlement.",
                      "Every movement of simulated credits, newest first.",
                    ][page]
                  }
                </p>
              </div>
              <div className="cash">
                <Wallet />
                Buyer balance <strong>{balance("buyer")} cr</strong>
              </div>
            </div>
            {page === 0 ? (
              <div className="grid">
                <form className="card" onSubmit={submit}>
                  <h2>
                    <FileText />
                    Job setup
                  </h2>
                  <label>
                    Invoice
                    <select
                      value={invoice}
                      onChange={(e) => setInvoice(e.target.value)}
                    >
                      {docs.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.document.split("\n")[0]} ·{" "}
                          {d.document.split("\n")[1].slice(8)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="paper">
                    <div>
                      <small>INVOICE</small>
                      <strong>{source[0]}</strong>
                      <span>{source[1]?.slice(8)}</span>
                    </div>
                    <div>
                      <small>TOTAL DUE</small>
                      <strong>
                        {source[2]?.replace("Total due USD ", "$")}
                      </strong>
                    </div>
                  </div>
                  <div className="pair">
                    {[
                      [budget, setBudget, "Budget", "cr"],
                      [deadline, setDeadline, "Deadline", "sec"],
                    ].map(([value, set, title, unit], i) => (
                      <label key={i}>
                        {String(title)}
                        <div className="num">
                          {i ? <Timer /> : <Coins />}
                          <input
                            type="number"
                            required
                            min="1"
                            max="2147483647"
                            value={String(value)}
                            onChange={(e) =>
                              (set as typeof setBudget)(e.target.value)
                            }
                          />
                          {String(unit)}
                        </div>
                      </label>
                    ))}
                  </div>
                  <fieldset>
                    <legend>Delivery scenario</legend>
                    {Object.entries(scenarios).map(([key, text]) => (
                      <label
                        key={key}
                        className={
                          key === scenario ? "choice checked" : "choice"
                        }
                      >
                        <input
                          type="radio"
                          name="scenario"
                          checked={key === scenario}
                          onChange={() => setScenario(key)}
                        />
                        {text}
                      </label>
                    ))}
                  </fieldset>
                  <button
                    className="post"
                    disabled={!online || !docs.length || busy}
                  >
                    {busy ? "Posting…" : "Post job"}
                    <ArrowRight />
                  </button>
                  {error && <p role="alert">{error}</p>}
                  <small className="note">
                    {browserDemo
                      ? "Simulated credits · Refresh to reset"
                      : "Recorded responses · Simulated credits"}
                  </small>
                </form>
                <div className="stack">
                  <section className="card market">
                    <h2>
                      <Radio />
                      Seller bids{" "}
                      {job ? (
                        <Status state={job.state} />
                      ) : (
                        <span className="status">Preview</span>
                      )}
                    </h2>
                    <p>
                      {job
                        ? job.invoice_id +
                          " · " +
                          job.budget +
                          " cr cap · " +
                          job.deadline_seconds +
                          "s deadline · " +
                          scenarios[job.scenario]
                        : "Indicative quotes before you post a job"}
                    </p>
                    <div className="bid labels">
                      <span>Seller agent</span>
                      <span>Quote</span>
                      <span>Time</span>
                      <span>Decision</span>
                    </div>
                    {(job?.bids.length ? job.bids : data.sellers).map((b) => (
                      <div
                        className={
                          "bid " + (job?.seller === b.id ? "winner" : "")
                        }
                        key={b.id}
                      >
                        <div className="agent">
                          <Bot id={b.id} />
                          <div>
                            <strong>{b.name}</strong>
                            <small>{b.id}</small>
                          </div>
                        </div>
                        <strong>{b.quote} cr</strong>
                        <span>{b.eta}s</span>
                        <div className="decision">
                          {b.counter && (
                            <strong>Counter · {b.counter} cr</strong>
                          )}
                          {b.reason ?? (active ? "Bidding…" : "Ready")}
                        </div>
                      </div>
                    ))}
                    <div className="result" aria-live="polite">
                      <ShieldCheck />
                      {!job
                        ? "Payment requires a verified vendor, invoice ID and total."
                        : active
                          ? job.reserved
                            ? job.reserved +
                              " cr reserved · " +
                              (job.scenario === "expired"
                                ? "Deadline"
                                : "Delivery") +
                              " in " +
                              seconds +
                              "s"
                            : "Comparing bids…"
                          : job.reason +
                            (job.price
                              ? " · " +
                                job.price +
                                " cr " +
                                job.state.toLowerCase()
                              : "")}
                    </div>
                  </section>
                  {job?.delivery?.length > 0 && (
                    <section className="card">
                      <h2>
                        <ShieldCheck />
                        Delivery check
                      </h2>
                      {job.delivery.map((c) => (
                        <div key={c.field} className="row">
                          {c.ok ? (
                            <CheckCircle2 color="#098961" />
                          ) : (
                            <XCircle color="#ce433a" />
                          )}
                          {
                            (
                              {
                                vendor: "Vendor",
                                invoice_id: "Invoice ID",
                                total_cents: "Total (cents)",
                              } as Record<string, string>
                            )[c.field]
                          }
                          <strong>
                            {!c.ok && "Expected " + c.expected + " · Received "}
                            {String(c.actual)}
                          </strong>
                        </div>
                      ))}
                    </section>
                  )}
                  <section className="card">
                    <h2>
                      <Activity />
                      Activity {job && <small>#{job.id.slice(0, 8)}</small>}
                    </h2>
                    {!entries.length && (
                      <p>Post a job to start the negotiation.</p>
                    )}
                    <div className="feed" key={entries[0]?.id}>
                      {entries.map((e) => (
                        <div key={e.id}>
                          <time>{clock(e.at)}</time>
                          {e.message}
                        </div>
                      ))}
                    </div>
                  </section>
                </div>
              </div>
            ) : (
              <section className="card list">
                {error && <p role="alert">{error}</p>}
                {page === 1
                  ? data.jobs.map((j) => (
                      <button key={j.id} onClick={() => open(j)}>
                        <time>{new Date(j.created_at).toLocaleString()}</time>
                        <strong>{j.invoice_id}</strong>
                        <span>{scenarios[j.scenario]}</span>
                        <span>
                          {j.budget} cr · {j.deadline_seconds}s
                        </span>
                        <Status state={j.state} />
                        <ArrowRight />
                      </button>
                    ))
                  : data.ledger.map((t) => (
                      <button
                        key={t.id}
                        onClick={async () => {
                          const target = data.jobs.find(
                            (j) => j.id === t.job_id,
                          );
                          if (target) {
                            open(target);
                            return;
                          }
                          if (browserDemo) return;
                          const lookup = tracker.beginClick();
                          try {
                            const loaded = await api("jobs/" + t.job_id);
                            if (tracker.shouldApplyClick(lookup)) open(loaded);
                          } catch {
                            if (tracker.shouldApplyClick(lookup))
                              setError("Could not load that job's details.");
                          }
                        }}
                      >
                        <time>{new Date(t.at).toLocaleString()}</time>
                        <span>#{t.job_id.slice(0, 8)}</span>
                        <span>
                          {label(t.source)} → {label(t.destination)}
                        </span>
                        <strong>{t.amount} cr</strong>
                        <ArrowRight />
                      </button>
                    ))}
                {!(page === 1 ? data.jobs : data.ledger).length && (
                  <p>No entries yet. Post a job in Marketplace.</p>
                )}
              </section>
            )}
            <section className="card funds">
              <h2>
                <Coins />
                Balances
              </h2>
              <div>
                {["buyer", "reserve", "S01", "S02", "S03"].map((id) => (
                  <div key={id}>
                    {id === "reserve" ? <LockKeyhole /> : <Bot id={id} />}
                    <div>
                      {label(id)}
                      <strong>
                        {id === "reserve" ? reserved : balance(id)} cr
                      </strong>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </>
        )}
      </main>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
