import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  Activity,
  ArrowRight,
  BarChart3,
  BookOpen,
  Clock3,
  CodeXml,
  Gauge,
  LayoutDashboard,
  ListChecks,
  Settings,
  ShieldAlert,
  Store,
  Users,
} from "lucide-react";
import DeveloperPortal from "./DeveloperPortal";
import Buyer from "./Buyer";
import Benchmarks from "./Benchmarks";
import { Remaining } from "./Seller";
import "./operations.css";

const pages = {
  Overview: LayoutDashboard,
  Marketplace: Store,
  Agents: Users,
  "Developer Portal": CodeXml,
  Jobs: ListChecks,
  "SLO & reliability": Gauge,
  Ledger: BookOpen,
  Audit: ShieldAlert,
  Benchmarks: BarChart3,
  Settings,
};
type Page = keyof typeof pages;
type Agent = {
  account: string;
  role: string;
  status: string;
  settled: number;
  paid: number;
  refunds: number;
  timeouts: number;
  p50: number | null;
  p95: number | null;
};
type Job = {
  id: string;
  state: string;
  stage: string;
  seller: string | null;
  price: number | null;
  deadline_at: string;
  next_action: string | null;
  created_at: string;
};
type Objective = {
  metric: string;
  limit_ms: number;
  target_pct: number;
  within: number;
  total: number;
};
type Controls = {
  awards_paused: boolean;
  paused_reason: string | null;
  workspace_suspended: boolean;
  suspended_reason: string | null;
};
type AuditEvent = {
  id: number;
  at: string;
  actor: string;
  action: string;
  target: string | null;
  reason: string | null;
  correlation_id: string | null;
};
type Summary = {
  jobs: Job[];
  activity: Record<string, number>;
  controls?: Controls;
} & (
  | {
      role: "buyer";
      grant: { account: string; per_job: number; daily: number };
    }
  | OwnerSummary
);
type OwnerSummary = {
  role: "owner";
  reconciliation?: { ok: boolean; discrepancy_count: number };
  grant: {
    account: string;
    per_job: number;
    daily: number;
    ack_ms: number;
    refund_ms: number;
    target_pct: number;
  };
  agents: Agent[];
  reliability: {
    groups: Objective[];
    violations: (Objective & {
      id: string;
      seller: string;
      due: string;
      elapsed_ms: number | null;
    })[];
  };
  transfers: {
    id: number;
    job_id: string;
    at: string;
    source: string;
    destination: string;
    amount: number;
    phase: string;
  }[];
};
type Detail = {
  routing: string;
  review_until?: string;
  review?: { document: string; fields: Record<string, string | number> };
  id: string;
  state: string;
  reason: string | null;
  price: number | null;
  seller: string | null;
  budget: number;
  deadline_seconds: number;
  bids?: {
    id: string;
    quote: number;
    counter: number | null;
    eta: number;
    reason: string;
  }[];
  events: { id: number; at: string; message: string }[];
};
const names: Record<string, string> = {
  review_required: "Owner review required",
  quotes: "Collecting quotes",
  counter: "Counter pending",
  acknowledgement: "Awaiting acknowledgement",
  delivery: "Awaiting result",
  processing: "Processing",
  worker_due: "Matching due",
  refund_due: "Refund due",
  ack: "Award acknowledgement",
  refund: "Expiry refund",
};
const time = (s: string) =>
  new Date(s).toISOString().slice(5, 23).replace("T", " ");
const ms = (n: number | null) => (n == null ? "—" : n.toLocaleString() + " ms");
const percent = (n: number, total: number) =>
  total ? ((100 * n) / total).toFixed(1) + "%" : "—";
const short = (id: string) => id.split(":").pop();
const label = (id: string) => id.slice(0, 8);

class AuthError extends Error {}

async function request(
  token: string,
  path: string,
  method = "GET",
  body?: object,
) {
  const response = await fetch("/api/" + path, {
    method,
    headers: {
      Authorization: "Bearer " + token,
      "Content-Type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    const message =
      response.status === 401
        ? "Key expired or revoked. Disconnect and reconnect."
        : typeof detail === "string"
          ? detail
          : "Request failed (" + response.status + ")";
    if (response.status === 401 || response.status === 403)
      throw new AuthError(message);
    throw Error(message);
  }
  return response.json();
}

function awardReason(detail: Detail) {
  if (!detail.bids) return "";
  const winner = detail.bids.find((b) => b.id === detail.seller);
  if (!winner) return "";
  const reason =
    detail.bids.length === 1
      ? "Only one seller submitted an offer."
      : "Feasible offers were ranked using " +
        detail.routing.replaceAll("_", " ") +
        ".";
  return (
    reason +
    (winner.counter != null
      ? " The exchange countered " +
        winner.quote +
        " cr with " +
        winner.counter +
        " cr."
      : "")
  );
}

function Timeline({ detail }: { detail: Detail }) {
  return (
    <section className="card">
      <h2>
        <Clock3 /> Execution timeline
      </h2>
      <p>
        Job {detail.id} · {detail.budget} cr cap · {detail.deadline_seconds}s
        deadline
      </p>
      {detail.seller && (
        <div className="decision">
          <strong>
            {short(detail.seller)} accepted {detail.price} cr
          </strong>
          {detail.bids && <p>{awardReason(detail)}</p>}
        </div>
      )}
      {detail.bids?.map((b) => (
        <div key={b.id} className="line">
          <b>{short(b.id)}</b>
          <span>
            {b.quote} cr · {b.eta}s{" "}
            {b.counter != null && "→ " + b.counter + " cr"}
          </span>
          <span>{b.reason}</span>
        </div>
      ))}
      <ol className="trace">
        {detail.events.map((e) => (
          <li key={e.id}>
            <time>{time(e.at).slice(6)} UTC</time>
            <span>
              {e.message
                .replace(/ · ack$/, " · Award acknowledged")
                .replace(/ · input$/, " · Invoice released to seller")
                .replace(/ · processing$/, " · Started processing")
                .replace(/ · delivery$/, " · Result submitted")
                .replace(/ · quote.request$/, " · Quote requested")}
            </span>
          </li>
        ))}
      </ol>
      <p>
        {detail.state} · {detail.reason || "Waiting for the next response"}
      </p>
    </section>
  );
}

function Targets({
  data,
  save,
  busy,
}: {
  data: OwnerSummary;
  save: (path: string, body: object) => Promise<boolean>;
  busy: boolean;
}) {
  const grant = data.grant;
  const [limits, setLimits] = useState({
    per_job: String(grant.per_job),
    daily: String(grant.daily),
  });
  const [limitsDirty, setLimitsDirty] = useState(false);
  const limitsEdit = useRef(0);
  const [objectives, setObjectives] = useState({
    ack_ms: String(grant.ack_ms),
    refund_ms: String(grant.refund_ms),
    target_pct: String(grant.target_pct),
  });
  const [objectivesDirty, setObjectivesDirty] = useState(false);
  const objectivesEdit = useRef(0);
  useEffect(() => {
    if (!limitsDirty)
      setLimits({
        per_job: String(grant.per_job),
        daily: String(grant.daily),
      });
  }, [grant.per_job, grant.daily, limitsDirty]);
  useEffect(() => {
    if (!objectivesDirty)
      setObjectives({
        ack_ms: String(grant.ack_ms),
        refund_ms: String(grant.refund_ms),
        target_pct: String(grant.target_pct),
      });
  }, [grant.ack_ms, grant.refund_ms, grant.target_pct, objectivesDirty]);
  async function submit(e: FormEvent<HTMLFormElement>, path: string) {
    e.preventDefault();
    const fields = path === "operations/limits" ? limits : objectives;
    const values = Object.fromEntries(
      Object.entries(fields).map(([name, value]) => [name, Number(value)]),
    );
    const editVersion =
      path === "operations/limits"
        ? limitsEdit.current
        : objectivesEdit.current;
    if (await save(path, values)) {
      if (path === "operations/limits" && limitsEdit.current === editVersion)
        setLimitsDirty(false);
      if (
        path === "operations/objectives" &&
        objectivesEdit.current === editVersion
      )
        setObjectivesDirty(false);
    }
  }
  return (
    <div className="ops-split">
      <form className="card" onSubmit={(e) => submit(e, "operations/limits")}>
        <h2>Buyer spending limits</h2>
        <p>
          {grant.account} · Simulated credits. Existing seller permissions stay
          in place. The per-job limit cannot exceed the daily limit.
        </p>
        <label>
          Per job (cr)
          <input
            className="num"
            name="per_job"
            type="number"
            required
            min={1}
            max={Number(limits.daily) || 2147483647}
            value={limits.per_job}
            onChange={(e) => {
              limitsEdit.current += 1;
              setLimitsDirty(true);
              setLimits((s) => ({ ...s, per_job: e.target.value }));
            }}
          />
        </label>
        <label>
          Daily (cr, UTC)
          <input
            className="num"
            name="daily"
            type="number"
            required
            min={1}
            max={2147483647}
            value={limits.daily}
            onChange={(e) => {
              limitsEdit.current += 1;
              setLimitsDirty(true);
              setLimits((s) => ({ ...s, daily: e.target.value }));
            }}
          />
        </label>
        <button className="post" disabled={busy}>
          Save limits
        </button>
      </form>
      <form
        className="card"
        onSubmit={(e) => submit(e, "operations/objectives")}
      >
        <h2>Service objectives</h2>
        <p>
          Applies to new awards. Targets never extend job deadlines or authorize
          payment.
        </p>
        <label>
          Acknowledge within (ms)
          <input
            className="num"
            type="number"
            name="ack_ms"
            min={1}
            max={300000}
            required
            value={objectives.ack_ms}
            onChange={(e) => {
              objectivesEdit.current += 1;
              setObjectivesDirty(true);
              setObjectives((s) => ({ ...s, ack_ms: e.target.value }));
            }}
          />
        </label>
        <label>
          Refund after expiry within (ms)
          <input
            className="num"
            type="number"
            name="refund_ms"
            min={1}
            max={300000}
            required
            value={objectives.refund_ms}
            onChange={(e) => {
              objectivesEdit.current += 1;
              setObjectivesDirty(true);
              setObjectives((s) => ({ ...s, refund_ms: e.target.value }));
            }}
          />
        </label>
        <label>
          Target compliance (%)
          <input
            className="num"
            type="number"
            name="target_pct"
            min={1}
            max={100}
            required
            value={objectives.target_pct}
            onChange={(e) => {
              objectivesEdit.current += 1;
              setObjectivesDirty(true);
              setObjectives((s) => ({ ...s, target_pct: e.target.value }));
            }}
          />
        </label>
        <button className="post" disabled={busy}>
          Save objectives
        </button>
      </form>
    </div>
  );
}

export default function Operations({
  token,
  owner,
  logout,
}: {
  token: string;
  owner: boolean;
  logout: () => void;
}) {
  const [page, go] = useState<Page>(owner ? "Overview" : "Marketplace");
  const [data, setData] = useState<Summary>();
  const [selected, select] = useState("");
  const [detail, setDetail] = useState<Detail>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [version, refresh] = useState(0);
  const [filter, setFilter] = useState("All");
  const [search, setSearch] = useState("");
  const [extraJobs, setExtraJobs] = useState<Job[]>([]);
  const [jobsCursor, setJobsCursor] = useState<string | null>(null);
  const [hasLoadedMore, setHasLoadedMore] = useState(false);
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([]);
  const [auditCursor, setAuditCursor] = useState<number | null>(null);
  const [auditHasMore, setAuditHasMore] = useState(false);
  const [statementJobId, setStatementJobId] = useState("");
  useEffect(() => {
    let active = true,
      timer: number;
    async function poll() {
      let stop = false;
      try {
        const summary: Summary = await request(token, "operations");
        if (summary.role !== (owner ? "owner" : "buyer"))
          throw new AuthError(
            "Wrong workspace role. Disconnect and select the role for this key.",
          );
        const job =
          selected && page === "Jobs"
            ? await request(token, "operations/jobs/" + selected)
            : undefined;
        const audit =
          owner && page === "Audit"
            ? await request(token, "operations/audit?limit=50")
            : undefined;
        if (active) {
          setData(summary);
          setDetail(job);
          if (audit) {
            setAuditEvents((prev) => {
              if (!auditHasMore || !prev.length) return audit.events;
              const fresh = audit.events as AuditEvent[];
              const seen = new Set(fresh.map((ev) => ev.id));
              return [...fresh, ...prev.filter((ev) => !seen.has(ev.id))];
            });
            if (!auditHasMore) setAuditCursor(audit.next_before_id);
          }
          setError("");
        }
      } catch (e) {
        if (active) {
          if (owner && (e as Error).message === "Register a buyer first") {
            navigate("Developer Portal");
            return;
          }
          setError((e as Error).message);
          if (e instanceof AuthError) {
            stop = true;
            setData(undefined);
            setDetail(undefined);
          }
        }
      }
      if (active && !stop) timer = window.setTimeout(poll, 2000);
    }
    if (!["Marketplace", "Benchmarks", "Developer Portal"].includes(page))
      poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [token, owner, selected, page, version, auditHasMore]);
  function navigate(p: Page) {
    go(p);
    setNotice("");
    setError("");
    setFilter("All");
    setSearch("");
    select("");
    setDetail(undefined);
    setExtraJobs([]);
    setJobsCursor(null);
    setHasLoadedMore(false);
    setAuditEvents([]);
    setAuditCursor(null);
    setAuditHasMore(false);
  }
  async function loadMoreJobs() {
    if (hasLoadedMore && !jobsCursor) return;
    // The overview mixes soonest active and latest closed jobs. Only the
    // chronological history endpoint can supply a gap-free cursor.
    setBusy(true);
    setNotice("");
    try {
      const visible = new Set(mergedJobs.map((job) => job.id));
      const history: Job[] = [];
      let cursor = jobsCursor;
      do {
        const params = new URLSearchParams({ limit: "50" });
        if (cursor) params.set("before_id", cursor);
        const pageData = await request(token, `operations/jobs?${params}`);
        const batch: Job[] = pageData.jobs;
        history.push(...batch);
        cursor = pageData.next_before_id;
        if (batch.some((job) => !visible.has(job.id))) break;
      } while (cursor);
      setHasLoadedMore(true);
      setExtraJobs((prev) => [...prev, ...history]);
      setJobsCursor(cursor);
    } catch (e) {
      setFailed(true);
      setNotice((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function loadMoreAudit() {
    if (!auditCursor) return;
    setBusy(true);
    try {
      const pageData = await request(
        token,
        `operations/audit?limit=50&before_id=${auditCursor}`,
      );
      setAuditEvents((prev) => {
        const seen = new Set(prev.map((ev) => ev.id));
        return [
          ...prev,
          ...(pageData.events as AuditEvent[]).filter((ev) => !seen.has(ev.id)),
        ];
      });
      setAuditHasMore(true);
      setAuditCursor(pageData.next_before_id);
    } catch (e) {
      setFailed(true);
      setNotice((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function downloadStatementCsv() {
    setBusy(true);
    setNotice("");
    setFailed(false);
    try {
      const params = new URLSearchParams({ format: "csv" });
      if (statementJobId.trim()) params.set("job_id", statementJobId.trim());
      const response = await fetch(
        "/api/operations/statement?" + params.toString(),
        {
          cache: "no-store",
          headers: { Authorization: "Bearer " + token },
        },
      );
      if (!response.ok) {
        if ([401, 403].includes(response.status)) {
          logout();
          return;
        }
        const err = (await response.json().catch(() => null))?.detail;
        throw Error(
          typeof err === "string"
            ? err
            : `Statement export failed (${response.status}).`,
        );
      }
      const csv = await response.text();
      const url = URL.createObjectURL(
        new Blob([csv], { type: "text/csv;charset=utf-8" }),
      );
      const link = document.createElement("a");
      link.href = url;
      link.download = "a2a-statement.csv";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setNotice("Statement CSV downloaded.");
    } catch (e) {
      setFailed(true);
      setNotice((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function open(id: string) {
    if (page !== "Jobs") navigate("Jobs");
    if (id !== selected) setDetail(undefined);
    select(id);
  }
  async function change(path: string, body?: object): Promise<boolean> {
    setBusy(true);
    setFailed(false);
    setNotice("");
    try {
      const updated = await request(token, path, body ? "PUT" : "POST", body);
      setNotice(path.endsWith("/review") ? updated.reason : "Changes saved.");
      if (
        updated &&
        (path === "operations/limits" || path === "operations/objectives")
      ) {
        setData((d) => (d ? { ...d, grant: { ...d.grant, ...updated } } : d));
      }
      refresh((v) => v + 1);
      return true;
    } catch (e) {
      if (e instanceof AuthError) {
        logout();
        return false;
      }
      setFailed(true);
      setNotice((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }
  const a = data?.activity;
  const mergedJobs = extraJobs.length
    ? [
        ...(data?.jobs ?? []),
        ...extraJobs.filter(
          (ej) => !(data?.jobs ?? []).some((dj) => dj.id === ej.id),
        ),
      ]
    : data?.jobs || [];
  const active = mergedJobs.filter((j) => j.stage !== "closed");
  const jobs = (page === "Overview" ? active.slice(0, 6) : mergedJobs).filter(
    (j) =>
      (filter === "All" ||
        (filter === "Active"
          ? j.stage !== "closed"
          : filter === "History"
            ? j.stage === "closed"
            : !!j.stage?.endsWith("_due"))) &&
      [j.id, j.state, j.seller, names[j.stage ?? ""]]
        .join(" ")
        .toLowerCase()
        .includes(search.toLowerCase()),
  );
  const jobList = (
    <div className="job-list">
      {jobs.map((j) => (
        <button
          className={"line " + (selected === j.id ? "chosen" : "")}
          key={j.id}
          onClick={() => open(j.id)}
        >
          <span>
            <strong>{label(j.id)}</strong>
            <small>{j.seller ? short(j.seller) : "No award"}</small>
          </span>
          <span className={j.stage?.endsWith("_due") ? "urgent" : ""}>
            {names[j.stage ?? ""] || j.state}
          </span>
          <small>
            {j.next_action ? (
              <Remaining deadline={j.next_action} />
            ) : (
              time(j.created_at).slice(0, 14) + " UTC"
            )}
          </small>
          <ArrowRight />
        </button>
      ))}
      {!jobs.length && (
        <p className="quiet">
          {page === "Overview"
            ? "No active assignments. New work will appear here."
            : "No jobs match this view."}
        </p>
      )}
    </div>
  );
  return (
    <>
      <nav aria-label="Workspace" className="ops-nav">
        {(Object.keys(pages) as Page[]).map((p) => {
          if (
            (owner && p === "Marketplace") ||
            (!owner &&
              !["Marketplace", "Overview", "Jobs", "Benchmarks"].includes(p))
          )
            return null;
          const Icon = pages[p];
          return (
            <button
              key={p}
              className={page === p ? "on" : ""}
              aria-current={page === p ? "page" : undefined}
              onClick={() => navigate(p)}
            >
              <Icon />
              {p}
            </button>
          );
        })}
      </nav>
      {!owner && (
        <div hidden={page !== "Marketplace"}>
          <Buyer
            token={token}
            logout={logout}
            visible={page === "Marketplace"}
          />
        </div>
      )}
      {owner && page === "Developer Portal" ? (
        <div className="ops">
          <div className="title">
            <div>
              <h1>Developer Portal</h1>
              <p>
                Connect a seller and verify its first trade with simulated
                credits.
              </p>
            </div>
          </div>
          <DeveloperPortal token={token} />
        </div>
      ) : page === "Benchmarks" ? (
        <div className="ops-bench">
          <Benchmarks />
        </div>
      ) : (
        page !== "Marketplace" && (
          <div className="ops">
            <div className="title">
              <div>
                <h1>{page}</h1>
                <p>
                  {owner ? "Owner" : "Buyer"} ·{" "}
                  {data?.grant.account.split(":")[0]} · Simulated credits
                </p>
              </div>
              {data && (
                <span className="live">
                  <b />
                  Updates every 2s
                </span>
              )}
            </div>
            {error && (
              <p role="alert" aria-live="assertive">
                {error}
              </p>
            )}
            {notice && (
              <p
                role={failed ? "alert" : "status"}
                aria-live={failed ? "assertive" : "polite"}
              >
                {notice}
              </p>
            )}
            {data?.controls?.awards_paused && (
              <p role="alert" aria-live="assertive">
                New awards paused by operator
                {data.controls.paused_reason
                  ? ": " + data.controls.paused_reason
                  : ""}
                . Active refunds continue.
              </p>
            )}
            {data?.controls?.workspace_suspended && (
              <p role="alert" aria-live="assertive">
                Workspace suspended by operator
                {data.controls.suspended_reason
                  ? ": " + data.controls.suspended_reason
                  : ""}
                . Active refunds continue.
              </p>
            )}
            {data?.role === "owner" &&
              data.reconciliation &&
              !data.reconciliation.ok && (
                <p role="alert" aria-live="assertive">
                  Accounting discrepancy detected (
                  {data.reconciliation.discrepancy_count}). New awards are
                  blocked until reconciled.
                </p>
              )}
            {data && a && (
              <>
                {page === "Overview" && (
                  <>
                    <div className="ops-metrics">
                      {[
                        ["Active jobs", a.active_jobs ?? active.length],
                        ["Held credits", a.held],
                        ["Paid · 24h", a.paid],
                        ["Refunded · 24h", a.refunded],
                        ["Unmatched · 24h", a.unmatched ?? 0],
                        ["Unfunded · 24h", a.unfunded ?? 0],
                        [
                          "Quote coverage",
                          percent(a.quoted_24h ?? 0, a.submitted_24h ?? 0),
                        ],
                        ["Settlement p95", ms(a.settlement_p95_ms)],
                      ].map(([k, v]) => (
                        <div key={k}>
                          <span>{k}</span>
                          <strong>{v}</strong>
                        </div>
                      ))}
                    </div>
                    <div className="ops-split">
                      <section className="card">
                        <h2>
                          <Activity /> Active assignments
                        </h2>
                        {jobList}
                        <button
                          className="trade-action"
                          onClick={() => {
                            navigate("Jobs");
                            setFilter("Active");
                          }}
                        >
                          View all active jobs <ArrowRight />
                        </button>
                      </section>
                      <section className="card">
                        <h2>
                          <ListChecks /> Waiting on
                        </h2>
                        {Object.entries({
                          "Owner review required": a.review_required,
                          "Seller quotes": a.quotes,
                          "Counter decisions": a.counter,
                          "Award acknowledgements": a.acknowledgement,
                          Processing: a.processing,
                          "Delivery after acknowledgement":
                            a.delivery - a.processing,
                          "Matching overdue": a.worker_due,
                          "Refunds overdue": a.refund_due,
                        }).map(([k, v]) => (
                          <div
                            className={
                              "line " +
                              (k.includes("overdue") && v ? "urgent" : "")
                            }
                            key={k}
                          >
                            <span>{k}</span>
                            <strong>{v}</strong>
                          </div>
                        ))}
                      </section>
                    </div>
                  </>
                )}
                {page === "Agents" && data.role === "owner" && (
                  <section className="card">
                    <h2>
                      <Users /> Workspace agents
                    </h2>
                    <p>
                      Last 24 hours · Success is the paid share of settled jobs.
                      Owner rejections and delivery timeouts count as refunds.
                      We exclude probes, expired reviews and operator
                      suspensions. Latency runs from reservation to delivery or
                      timeout.
                    </p>
                    <div className="scroll">
                      <table>
                        <thead>
                          <tr>
                            {[
                              "Agent",
                              "Status",
                              "Settled",
                              "Success",
                              "p50",
                              "p95",
                              "Refunds",
                              "Timeouts",
                              ...(owner ? ["Control"] : []),
                            ].map((h) => (
                              <th key={h}>{h}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {data.agents.map((s) => (
                            <tr key={s.account}>
                              <td>
                                <strong>{short(s.account)}</strong>
                                <small>{s.role}</small>
                              </td>
                              <td>
                                <span className={"tag " + s.status}>
                                  {s.status}
                                </span>
                              </td>
                              {s.role === "seller" ? (
                                <>
                                  <td>{s.settled}</td>
                                  <td>{percent(s.paid, s.settled)}</td>
                                  <td>{ms(s.p50)}</td>
                                  <td>{ms(s.p95)}</td>
                                  <td>{s.refunds}</td>
                                  <td>{s.timeouts}</td>
                                </>
                              ) : (
                                <td colSpan={6}>
                                  Buyer · {data.grant.per_job} cr per job ·{" "}
                                  {data.grant.daily} cr daily
                                </td>
                              )}
                              {owner && (
                                <td>
                                  {!["Expired", "Revoked"].includes(
                                    s.status,
                                  ) && (
                                    <button
                                      disabled={busy}
                                      className="trade-action"
                                      onClick={() =>
                                        change(
                                          "registry/" +
                                            s.account +
                                            (s.status === "Paused"
                                              ? "/resume"
                                              : "/pause"),
                                        )
                                      }
                                    >
                                      {s.status === "Paused"
                                        ? "Resume"
                                        : "Pause"}{" "}
                                      {short(s.account)}
                                    </button>
                                  )}
                                </td>
                              )}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    {owner && (
                      <p>
                        Pausing stops new awards. Existing deliveries and
                        refunds can finish.
                      </p>
                    )}
                  </section>
                )}
                {page === "Jobs" && (
                  <div className="ops-split">
                    <section className="card">
                      <h2>Active jobs and history</h2>
                      <p>
                        Up to 100 soonest active jobs and the latest 100 closed
                        jobs.
                      </p>
                      <div className="ops-filters">
                        <select
                          aria-label="Job view"
                          value={filter}
                          onChange={(e) => setFilter(e.target.value)}
                        >
                          {["All", "Active", "History", "Overdue"].map((v) => (
                            <option key={v}>{v}</option>
                          ))}
                        </select>
                        <input
                          className="num"
                          aria-label="Find a job"
                          placeholder="Job ID, seller or state"
                          value={search}
                          onChange={(e) => setSearch(e.target.value)}
                        />
                      </div>
                      {jobList}
                      {(!hasLoadedMore
                        ? (data?.jobs.length ?? 0) >= 100
                        : !!jobsCursor) && (
                        <button
                          type="button"
                          className="trade-action"
                          disabled={busy}
                          onClick={() => void loadMoreJobs()}
                        >
                          Load older jobs
                        </button>
                      )}
                    </section>
                    {detail ? (
                      <div className="stack">
                        {owner && detail.review && detail.review_until && (
                          <form
                            className="card"
                            key={detail.id}
                            onSubmit={(e) => e.preventDefault()}
                          >
                            <h2>Review delivery</h2>
                            <p>
                              Review ·{" "}
                              <Remaining deadline={detail.review_until} /> ·{" "}
                              {detail.price} cr held
                            </p>
                            <h3>Source invoice</h3>
                            <p style={{ whiteSpace: "pre-wrap" }}>
                              {detail.review.document}
                            </p>
                            <h3>Submitted fields</h3>
                            {Object.entries(detail.review.fields).map(
                              ([field, value]) => (
                                <p key={field}>
                                  {field} · {value}
                                  {field === "total_cents" &&
                                    typeof value === "number" &&
                                    Number.isSafeInteger(value) &&
                                    " (" +
                                      (value / 100).toLocaleString("en-US", {
                                        style: "currency",
                                        currency: "USD",
                                      }) +
                                      ")"}
                                </p>
                              ),
                            )}
                            <label>
                              Reason
                              <input
                                required
                                name="reason"
                                maxLength={500}
                                pattern=".*\S.*"
                              />
                            </label>
                            <div className="pair">
                              {(
                                [
                                  ["reject", "Reject and refund"],
                                  ["accept", "Accept and pay"],
                                ] as const
                              ).map(([decision, text]) => (
                                <button
                                  key={decision}
                                  type="button"
                                  disabled={busy}
                                  onClick={(e) => {
                                    const form = e.currentTarget.form;
                                    if (!form || !form.reportValidity()) return;
                                    void change(
                                      "jobs/" + detail.id + "/review",
                                      {
                                        decision,
                                        reason: new FormData(form).get(
                                          "reason",
                                        ),
                                      },
                                    );
                                  }}
                                >
                                  {text}
                                </button>
                              ))}
                            </div>
                          </form>
                        )}
                        <Timeline detail={detail} />
                      </div>
                    ) : (
                      <section className="card">
                        <h2>
                          <Clock3 /> Execution timeline
                        </h2>
                        <p>
                          {selected
                            ? "Loading job…"
                            : "Select a job to inspect offers, decisions and events."}
                        </p>
                      </section>
                    )}
                  </div>
                )}
                {page === "SLO & reliability" && data.role === "owner" && (
                  <>
                    <section className="card">
                      <h2>
                        <Gauge /> Service objectives
                      </h2>
                      <p>
                        New awards · Acknowledge within {ms(data.grant.ack_ms)}{" "}
                        · Refund within {ms(data.grant.refund_ms)} of expiry ·
                        Target {data.grant.target_pct}%
                      </p>
                      <p>
                        Last 24 hours by target due time. Only elapsed windows
                        count. Unresolved misses count immediately when due.
                      </p>
                      {data.reliability.groups.map((g) => (
                        <div
                          className="line"
                          key={[g.metric, g.limit_ms, g.target_pct].join("-")}
                        >
                          <strong>
                            {names[g.metric]} · {ms(g.limit_ms)}
                          </strong>
                          <span>
                            {g.within}/{g.total} within target · {g.target_pct}%
                            goal
                          </span>
                          <b
                            className={
                              g.within * 100 < g.total * g.target_pct
                                ? "urgent"
                                : "good"
                            }
                          >
                            {percent(g.within, g.total)}
                          </b>
                        </div>
                      ))}
                      {!data.reliability.groups.length && (
                        <p className="quiet">
                          No completed measurement windows yet.
                        </p>
                      )}
                    </section>
                    <section className="card">
                      <h2>Recent violations</h2>
                      <p>
                        Latest 50 missed targets in the last 24 hours. Select a
                        row to inspect the job.
                      </p>
                      {data.reliability.violations.map((v) => (
                        <button
                          className="line"
                          onClick={() => open(v.id)}
                          key={v.metric + v.id}
                        >
                          <strong>{label(v.id)}</strong>
                          <span>
                            {names[v.metric]} ·{" "}
                            {v.metric === "ack" ? short(v.seller) : "Exchange"}
                          </span>
                          <span>{time(v.due)} UTC</span>
                          <span>
                            {v.elapsed_ms == null
                              ? "Not recorded"
                              : ms(v.elapsed_ms)}{" "}
                            / {ms(v.limit_ms)}
                          </span>
                        </button>
                      ))}
                      {!data.reliability.violations.length && (
                        <p className="quiet">
                          No violations recorded in this window.
                        </p>
                      )}
                    </section>
                  </>
                )}
                {page === "Ledger" && data.role === "owner" && (
                  <section className="card">
                    <h2>
                      <BookOpen /> Latest 100 transfers
                    </h2>
                    <div className="ops-filters">
                      <input
                        className="num"
                        aria-label="Filter statement by job ID"
                        placeholder="Optional job UUID for CSV"
                        value={statementJobId}
                        onChange={(e) => setStatementJobId(e.target.value)}
                      />
                      <button
                        type="button"
                        className="trade-action"
                        disabled={busy}
                        onClick={() => void downloadStatementCsv()}
                      >
                        Download CSV statement
                      </button>
                    </div>
                    {data.reconciliation && (
                      <p role="status">
                        Reconciliation:{" "}
                        {data.reconciliation.ok
                          ? "Balanced"
                          : `${data.reconciliation.discrepancy_count} discrepancy found`}
                      </p>
                    )}
                    {data.transfers.map((t) => (
                      <button
                        className="line"
                        key={t.id}
                        onClick={() => open(t.job_id)}
                      >
                        <strong>
                          #{t.id} · {t.phase}
                        </strong>
                        <span>
                          {t.source.startsWith("reserve/")
                            ? "Reserve"
                            : short(t.source)}{" "}
                          →{" "}
                          {t.destination.startsWith("reserve/")
                            ? "Reserve"
                            : short(t.destination)}
                        </span>
                        <span>{label(t.job_id)}</span>
                        <small>{time(t.at)} UTC</small>
                        <b>{t.amount} cr</b>
                      </button>
                    ))}
                    {!data.transfers.length && (
                      <p className="quiet">No credits have moved yet.</p>
                    )}
                  </section>
                )}
                {page === "Audit" && data.role === "owner" && (
                  <section className="card">
                    <h2>
                      <ShieldAlert /> Redacted audit log
                    </h2>
                    <p>
                      Append-only workspace changes. Tokens, invoice text and
                      free-text review notes are excluded.
                    </p>
                    {auditEvents.map((ev) => (
                      <div className="line" key={ev.id}>
                        <strong>{ev.action}</strong>
                        <span>
                          {short(ev.actor)}
                          {ev.target ? " → " + short(ev.target) : ""}
                        </span>
                        <span>{ev.reason ?? "—"}</span>
                        <small>
                          {time(ev.at)} UTC
                          {ev.correlation_id
                            ? " · " + ev.correlation_id.slice(0, 8)
                            : ""}
                        </small>
                      </div>
                    ))}
                    {!auditEvents.length && (
                      <p className="quiet">No audit events recorded yet.</p>
                    )}
                    {auditCursor && (
                      <button
                        type="button"
                        className="trade-action"
                        disabled={busy}
                        onClick={() => void loadMoreAudit()}
                      >
                        Load older events
                      </button>
                    )}
                  </section>
                )}
                {page === "Settings" && data.role === "owner" && (
                  <Targets data={data} save={change} busy={busy} />
                )}
              </>
            )}
          </div>
        )
      )}
    </>
  );
}
