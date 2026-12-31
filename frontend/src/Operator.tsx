import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  Activity,
  ArrowLeftRight,
  ArrowRight,
  Boxes,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  Clock3,
  Coins,
  History,
  LayoutDashboard,
  LogOut,
  Pause,
  Play,
  RefreshCw,
  Search,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import type { Session } from "./ManagedLogin";
import "./operator.css";

type Workspace = {
  workspace: string;
  buyer_account: string;
  credits: number;
  held: number;
  active_jobs: number;
  overdue_jobs: number;
  paid: number;
  refunded: number;
  unmatched: number;
  unfunded: number;
  canceled: number;
  suspended: boolean;
  suspended_reason: string | null;
  discrepancy_count: number;
};
type Agent = {
  account: string;
  role: "buyer" | "seller";
  workspace: string;
  credits: number;
  capacity: number | null;
  in_use: number;
  heartbeat: string | null;
  status: string;
};
type Job = {
  id: string;
  workspace: string;
  buyer_account: string;
  seller: string | null;
  price: number | null;
  state: string;
  created_at: string;
  settled_at: string | null;
  reserved: number;
  overdue: boolean;
};
type Overview = {
  controls: {
    awards_paused: boolean;
    paused_reason: string | null;
    updated_at: string | null;
    updated_by: string | null;
  };
  reconciled: boolean;
  workspaces: Workspace[];
  agents: Agent[];
  jobs: Job[];
};
type Entry = {
  id: number;
  at: string;
  action: string;
  workspace: string | null;
  actor: string;
  reason: string | null;
  target: string | null;
  correlation_id: string | null;
};
type Audit = { events: Entry[]; next_before_id: number | null };
type Ledger = {
  workspaces: {
    workspace: string;
    accounts_checked: number;
    jobs_checked: number;
    discrepancies: {
      kind: string;
      account?: string;
      job_id?: string;
      state?: string;
      expected?: number;
      actual?: number;
    }[];
  }[];
};
type Change = { workspace?: Workspace; stop: boolean };
const tabs = {
  Overview: LayoutDashboard,
  Workspaces: Boxes,
  Agents: Users,
  Jobs: Activity,
  "Audit log": History,
};
type Tab = keyof typeof tabs;
const outcomes = [
  "Paid",
  "Refunded",
  "Active",
  "Unmatched",
  "Unfunded",
  "Canceled",
];
const outcome = (job: Job) =>
  ["OPEN", "RESERVED"].includes(job.state) ? "Active" : title(job.state);
const title = (value: string) =>
  value[0].toUpperCase() + value.slice(1).toLowerCase().replaceAll("_", " ");
const format = (value: number) => value.toLocaleString();
const when = (date: string) =>
  new Date(date).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    second: "2-digit",
  });
const online = (agent: Agent) => ["Busy", "Online"].includes(agent.status);

async function request<T>(
  token: string,
  path: string,
  body?: object,
  signal?: AbortSignal,
): Promise<T> {
  const r = await fetch("/api/operator/" + path, {
    method: body ? "PUT" : "GET",
    signal: AbortSignal.any([
      ...(signal ? [signal] : []),
      AbortSignal.timeout(15000),
    ]),
    cache: "no-store",
    headers: {
      Authorization: "Bearer " + token,
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  }).catch((error) => {
    if (signal?.aborted) throw error;
    throw Error(
      "The gateway did not respond. Check your connection and refresh.",
    );
  });
  if (!r.ok)
    throw Error(
      r.status === 401 || r.status === 403
        ? "Access expired. Sign in again."
        : "Unable to load the latest records. Try refreshing.",
    );
  return r.json();
}

function Dialog({
  label,
  children,
  close,
  locked = false,
}: {
  label: string;
  children: ReactNode;
  close: () => void;
  locked?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const node = ref.current!;
    node.showModal();
    node.querySelector("textarea")?.focus();
    return () => node.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={label}
      onCancel={(event) => {
        event.preventDefault();
        if (!locked) close();
      }}
    >
      <div className="op-head">
        <h2>{label}</h2>
        <button aria-label="Close" disabled={locked} onClick={close}>
          <X />
        </button>
      </div>
      {children}
    </dialog>
  );
}

function SessionWarning({ expires }: { expires: number }) {
  const [soon, setSoon] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(
      () => setSoon(true),
      Math.max(0, expires * 1000 - Date.now() - 60000),
    );
    return () => window.clearTimeout(timer);
  }, [expires]);
  return soon ? (
    <div className="op-warning" role="status">
      <Clock3 />
      Your session ends at {new Date(expires * 1000).toLocaleTimeString()}.
      Unsaved changes will be lost.
    </div>
  ) : null;
}

function Status({ value }: { value: string }) {
  const variant = [
    "Active",
    "Online",
    "Paid",
    "Reconciled",
    "Awards active",
  ].includes(value)
    ? "good"
    : [
          "Overdue",
          "Offline",
          "Discrepancy",
          "Revoked",
          "Expired",
          "Suspended",
        ].includes(value)
      ? "bad"
      : ["Busy", "Refunded", "Paused", "Awards paused", "Reserved"].includes(
            value,
          )
        ? "warn"
        : "neutral";
  return <span className={"op-status " + variant}>{value}</span>;
}

function Outcomes({
  values,
  select,
}: {
  values: number[];
  select: (value: string) => void;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const total = values.reduce((a, b) => a + b, 0);
  const sectors = values.map((n, i) => ({
    n,
    i,
    start: (values.slice(0, i).reduce((a, b) => a + b, 0) * 100) / (total || 1),
    percent: (n * 100) / (total || 1),
  }));
  return (
    <div className="op-breakdown">
      <div className="op-ring">
        <svg viewBox="0 0 120 120" aria-hidden="true">
          <circle
            cx="60"
            cy="60"
            r="50"
            fill="none"
            stroke="#edf0f6"
            strokeWidth="13"
          />
          {sectors
            .filter((s) => s.n)
            .map(({ i, percent, start }) => (
              <circle
                key={i}
                className={"op-c" + i}
                cx="60"
                cy="60"
                r="50"
                fill="none"
                pathLength={100}
                strokeWidth={hover === i ? 16 : 13}
                strokeDasharray={
                  Math.max(0.05, percent - (percent === 100 ? 0 : 0.9)) + " 100"
                }
                strokeDashoffset={-start}
                transform="rotate(-90 60 60)"
                onMouseEnter={() => setHover(i)}
                onMouseLeave={() => setHover(null)}
                onClick={() => select(outcomes[i])}
              />
            ))}
        </svg>
        <div>
          <strong>
            {hover === null
              ? format(total)
              : Math.round(sectors[hover].percent) + "%"}
          </strong>
          <span>{hover === null ? "Total jobs" : outcomes[hover]}</span>
        </div>
      </div>
      <div className="op-legend">
        {sectors.map(({ i, n }) => (
          <button
            key={i}
            className={hover === i ? "highlight" : ""}
            onMouseEnter={() => setHover(i)}
            onMouseLeave={() => setHover(null)}
            onFocus={() => setHover(i)}
            onBlur={() => setHover(null)}
            onClick={() => select(outcomes[i])}
          >
            <i className={"op-c" + i} />
            {outcomes[i]}
            <strong>{format(n)}</strong>
          </button>
        ))}
      </div>
    </div>
  );
}

function AgentRow({
  agent,
  compact = false,
}: {
  agent: Agent;
  compact?: boolean;
}) {
  const seller = agent.role === "seller";
  return (
    <div className="op-agent">
      <span className={"op-avatar " + agent.role}>
        {agent.account.split(":").at(-1)?.slice(0, 2).toUpperCase()}
      </span>
      <div className="op-grow">
        <strong>{agent.account}</strong>
        <small>
          {title(agent.role)}
          {seller &&
            " · " + agent.in_use + "/" + agent.capacity + " slots used"}
        </small>
      </div>
      {!compact && (
        <div className="op-agent-stats">
          <span>{format(agent.credits)} credits</span>
          <small>
            {!seller
              ? "Buyer balance"
              : agent.heartbeat
                ? "Heartbeat " + when(agent.heartbeat)
                : "No heartbeat"}
          </small>
        </div>
      )}
      <Status value={agent.status} />
    </div>
  );
}

function AuditLog({
  token,
  workspace,
  search,
}: {
  token: string;
  workspace: string;
  search: string;
}) {
  const [events, setEvents] = useState<Entry[]>([]);
  const [cursor, setCursor] = useState<number | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [pageRequest, setPageRequest] = useState<{ before?: number }>({});
  useEffect(() => {
    const ctrl = new AbortController();
    const { before } = pageRequest;
    const params = new URLSearchParams({ limit: "50" });
    if (workspace) params.set("workspace", workspace);
    if (before) params.set("before_id", String(before));
    setBusy(true);
    request<Audit>(token, "audit?" + params, undefined, ctrl.signal)
      .then((page) => {
        setEvents((old) => (before ? [...old, ...page.events] : page.events));
        setCursor(page.next_before_id);
        setError("");
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setBusy(false);
      });
    return () => ctrl.abort();
  }, [token, workspace, pageRequest]);
  const visible = events.filter((e) =>
    [
      e.action,
      e.actor,
      e.target,
      e.reason,
      e.correlation_id,
      e.id,
      e.workspace,
      e.action.replaceAll(".", " "),
    ]
      .join(" ")
      .replaceAll("_", " ")
      .toLowerCase()
      .includes(search.replaceAll("_", " ")),
  );
  return (
    <section className="op-panel">
      <h2>Audit events</h2>
      {error && <p role="alert">{error}</p>}
      {visible.map((e) => (
        <details key={e.id}>
          <summary>
            <History />
            <span className="op-grow">
              <strong>{title(e.action.replaceAll(".", " "))}</strong>
              <small>
                {e.actor} · {e.workspace || "Platform"}
              </small>
            </span>
            <time>{when(e.at)}</time>
            <ChevronRight />
          </summary>
          <dl>
            <dt>Target</dt>
            <dd>{e.target || "Platform"}</dd>
            <dt>Reason</dt>
            <dd>{e.reason || "No reason recorded"}</dd>
            <dt>Reference</dt>
            <dd>{e.correlation_id || e.id}</dd>
          </dl>
        </details>
      ))}
      {busy ? (
        <p role="status">Loading events…</p>
      ) : (
        !visible.length &&
        !error && (
          <p role="status">
            {events.length
              ? "No matches in the loaded events. Try another search."
              : "No audit events recorded for this view."}
          </p>
        )
      )}
      {cursor && (
        <button
          className="op-link"
          disabled={busy}
          onClick={() => setPageRequest({ before: cursor })}
        >
          {error ? "Retry loading events" : "Load older events"}
        </button>
      )}
    </section>
  );
}

export default function Operator({
  session,
  logout,
  authError,
}: {
  session: Session;
  logout: () => void;
  authError: string;
}) {
  const { token } = session;
  const heading = useRef<HTMLHeadingElement>(null);
  const [tab, setTab] = useState<Tab>("Overview");
  const [data, setData] = useState<Overview>();
  const [updated, setUpdated] = useState<Date>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [filter, setFilter] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [query, setQuery] = useState("");
  const [auditTick, setAuditTick] = useState(0);
  const [change, setChange] = useState<Change>();
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState("");
  const [ledger, setLedger] = useState<Ledger>();
  const [checking, setChecking] = useState(false);
  const [auto, setAuto] = useState(true);
  const current = useRef<AbortController>();
  const refresh = useCallback(async () => {
    current.current?.abort();
    const ctrl = new AbortController();
    current.current = ctrl;
    setBusy(true);
    try {
      const result = await request<Overview>(
        token,
        "overview",
        undefined,
        ctrl.signal,
      );
      if (!Array.isArray(result.agents) || !Array.isArray(result.jobs))
        throw Error(
          "This gateway version does not support operator activity. Update the gateway and refresh.",
        );
      if (!ctrl.signal.aborted) {
        setData(result);
        setUpdated(new Date());
        setError("");
      }
    } catch (e) {
      if (!ctrl.signal.aborted) setError((e as Error).message);
    } finally {
      if (!ctrl.signal.aborted) setBusy(false);
    }
  }, [token]);
  useEffect(() => {
    refresh();
    return () => current.current?.abort();
  }, [refresh]);
  useEffect(() => {
    if (!auto || change || ledger || tab === "Audit log") return;
    const timer = setInterval(() => {
      if (!document.hidden && !busy) refresh();
    }, 15000);
    return () => clearInterval(timer);
  }, [auto, change, ledger, tab, refresh, busy]);
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
  }, [tab]);
  function go(page: Tab, scope = "", kind = "") {
    setTab(page);
    setQuery("");
    setWorkspace(scope);
    setFilter(kind);
    setMessage("");
    if (page === tab) heading.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
  function openChange(intent: Change) {
    setReason("");
    setFailure("");
    setMessage("");
    setChange(intent);
  }
  async function submit() {
    if (!change || saving || !reason.trim() || failure) return;
    const { workspace: ws, stop } = change;
    setSaving(true);
    try {
      const path = ws
        ? "workspaces/" + encodeURIComponent(ws.workspace) + "/suspension"
        : "awards";
      await request(token, path, {
        [ws ? "suspended" : "paused"]: stop,
        reason: reason.trim(),
      });
      setChange(undefined);
      setMessage(
        ws
          ? ws.workspace + (stop ? " suspended." : " restored.")
          : stop
            ? "New awards paused."
            : "New awards resumed.",
      );
      await refresh();
    } catch {
      setFailure(
        "Could not confirm the result. Close this window and refresh before trying again.",
      );
      setError("Check the current status before making another change.");
    } finally {
      setSaving(false);
    }
  }
  async function reconcile() {
    setChecking(true);
    setMessage("");
    try {
      setLedger(await request<Ledger>(token, "reconciliation"));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setChecking(false);
    }
  }
  const paused = data?.controls.awards_paused;
  const list = data?.workspaces || [];
  const sum = (
    field:
      | "active_jobs"
      | "paid"
      | "refunded"
      | "unmatched"
      | "unfunded"
      | "canceled"
      | "held"
      | "credits"
      | "overdue_jobs",
  ) => list.reduce((s, w) => s + w[field], 0);
  const agents = data?.agents || [];
  const sellers = agents.filter((a) => a.role === "seller");
  const search = query.trim().toLowerCase();
  const matches = (w: string, text: string) =>
    (!workspace || workspace === w) && text.toLowerCase().includes(search);
  const filtered = list.filter(
    (w) =>
      matches(w.workspace, w.workspace + " " + w.buyer_account) &&
      (!filter ||
        (filter === "Suspended"
          ? w.suspended
          : filter === "Overdue"
            ? w.overdue_jobs > 0
            : filter === "Held"
              ? w.held > 0
              : !w.suspended)),
  );
  const roster = agents.filter(
    (a) =>
      matches(a.workspace, a.account + " " + a.role) &&
      (!filter || a.status === filter),
  );
  const jobs = (data?.jobs || []).filter(
    (j) =>
      matches(j.workspace, [j.id, j.seller, j.buyer_account].join(" ")) &&
      (!filter || outcome(j) === filter),
  );
  const disabled = !!error || busy || saving;
  const action = change?.workspace
    ? change.stop
      ? "Suspend workspace"
      : "Restore workspace"
    : change?.stop
      ? "Pause new awards"
      : "Resume new awards";
  const overview = tab === "Overview";
  const filters =
    tab === "Jobs"
      ? outcomes
      : tab === "Workspaces"
        ? ["Active", "Suspended", "Overdue", "Held"]
        : tab === "Agents"
          ? Array.from(
              new Set([...agents.map((a) => a.status), filter].filter(Boolean)),
            )
          : [];
  const workspaces = (
    <section className="op-panel">
      <div className="op-head">
        <h2>
          Workspaces <small>{filtered.length}</small>
        </h2>
        {overview && (
          <button className="op-link" onClick={() => go("Workspaces")}>
            Manage <ArrowRight />
          </button>
        )}
      </div>
      {!filtered.length && (
        <p role="status">
          {list.length
            ? "No workspaces match. Clear filters to see all workspaces."
            : "No workspaces yet. Provision a buyer to see its workspace here."}
        </p>
      )}
      {filtered.slice(0, overview ? 4 : undefined).map((w) => (
        <details key={w.workspace}>
          <summary>
            <span className="op-avatar">
              <Boxes />
            </span>
            <div className="op-grow">
              <strong>{w.workspace}</strong>
              <small>
                {w.active_jobs} active · {w.overdue_jobs} overdue
              </small>
            </div>
            <div className="op-balance">
              <strong>{format(w.credits)} credits</strong>
              <small>{format(w.held)} held</small>
            </div>
            <Status
              value={
                w.discrepancy_count
                  ? "Discrepancy"
                  : w.suspended
                    ? "Suspended"
                    : w.overdue_jobs
                      ? "Overdue"
                      : "Active"
              }
            />
            <ChevronRight />
          </summary>
          <div className="op-inset">
            <strong>{w.buyer_account}</strong>
            <p>
              {w.paid} paid · {w.refunded} refunded · {w.discrepancy_count}{" "}
              ledger discrepancies
            </p>
            {w.suspended && <p>Suspended · {w.suspended_reason}</p>}
            <div className="op-buttons">
              <button onClick={() => go("Agents", w.workspace)}>Agents</button>
              <button onClick={() => go("Jobs", w.workspace)}>Jobs</button>
              <button onClick={() => go("Audit log", w.workspace)}>
                Audit log
              </button>
              <button
                disabled={disabled}
                className={w.suspended ? "op-link" : "op-danger"}
                onClick={() => openChange({ workspace: w, stop: !w.suspended })}
              >
                {w.suspended ? "Restore workspace" : "Suspend workspace"}
              </button>
            </div>
          </div>
        </details>
      ))}
    </section>
  );
  const rosterPanel = (
    <section className="op-panel">
      <div className="op-head">
        <h2>Agent status</h2>
        {overview && (
          <button className="op-link" onClick={() => go("Agents")}>
            View all <ArrowRight />
          </button>
        )}
      </div>
      {!overview && (
        <p>
          Online sellers have sent a heartbeat in the last minute. Busy sellers
          are online with all slots in use.
        </p>
      )}
      {!roster.length && (
        <p role="status">
          {agents.length
            ? "No agents match. Clear filters to see all agents."
            : "No agents registered yet. Buyers and sellers will appear here after provisioning."}
        </p>
      )}
      {roster.slice(0, overview ? 4 : undefined).map((agent) => (
        <AgentRow key={agent.account} agent={agent} compact={overview} />
      ))}
    </section>
  );
  const values = [
    sum("paid"),
    sum("refunded"),
    sum("active_jobs"),
    sum("unmatched"),
    sum("unfunded"),
    sum("canceled"),
  ];
  return (
    <div className="op-console">
      <aside>
        <div className="op-logo">
          <i>
            <ArrowLeftRight />
          </i>
          A2A Exchange
        </div>
        <span className="op-caption">Operator console</span>
        <div role="navigation" aria-label="Operator">
          {(Object.keys(tabs) as Tab[]).map((name) => {
            const Icon = tabs[name];
            return (
              <button
                key={name}
                aria-current={tab === name ? "page" : undefined}
                onClick={() => go(name)}
              >
                <Icon />
                {name}
              </button>
            );
          })}
        </div>
        <div className="op-user">
          <ShieldCheck />
          <div className="op-grow">
            Operator<small>{session.account}</small>
          </div>
          <button aria-label="Sign out" title="Sign out" onClick={logout}>
            <LogOut />
          </button>
        </div>
      </aside>
      <main>
        <div className="op-head op-top">
          <div>
            <h1 ref={heading} tabIndex={-1}>
              {overview ? "Platform overview" : tab}
            </h1>
            <small>
              {tab === "Audit log"
                ? "Refresh to check for new events"
                : updated
                  ? "Updated " + updated.toLocaleTimeString()
                  : "Waiting for data"}
            </small>
          </div>
          <div className="op-buttons">
            {tab !== "Audit log" && (
              <button aria-pressed={auto} onClick={() => setAuto(!auto)}>
                <Clock3 />
                Auto-refresh {auto ? "15s" : "off"}
              </button>
            )}
            <button
              aria-label="Refresh"
              title="Refresh"
              disabled={busy}
              onClick={() => {
                refresh();
                setAuditTick((n) => n + 1);
              }}
            >
              <RefreshCw />
            </button>
          </div>
        </div>
        <SessionWarning expires={session.expires} />
        {(error || authError) && (
          <div className="op-error" role="alert">
            <span>
              {authError || error}{" "}
              {data && error && "Displayed data may be stale."}
            </span>
            {error && !authError && (
              <button disabled={busy} onClick={refresh}>
                Retry
              </button>
            )}
          </div>
        )}
        {message && (
          <div className="op-notice" role="status">
            <CheckCircle2 />
            {message}
          </div>
        )}
        {!data && !error && <p role="status">Loading platform activity…</p>}
        {data && (
          <>
            {(overview || paused) && (
              <div className="op-control">
                <div className="op-grow">
                  <Status value={paused ? "Awards paused" : "Awards active"} />
                  <span>
                    {paused
                      ? "New assignments are blocked. Refunds continue."
                      : "An award assigns a seller to a job and reserves buyer credits."}
                  </span>
                  {paused && (
                    <small>
                      {data.controls.paused_reason} · {data.controls.updated_by}
                    </small>
                  )}
                </div>
                <button
                  disabled={disabled}
                  onClick={() => openChange({ stop: !paused })}
                >
                  {paused ? <Play /> : <Pause />}
                  {paused ? "Resume" : "Pause"} new awards
                </button>
              </div>
            )}
            {overview ? (
              <>
                <div className="op-metrics">
                  <button onClick={() => go("Jobs", "", "Active")}>
                    <span>
                      <Activity />
                      Active jobs
                    </span>
                    <strong>{format(sum("active_jobs"))}</strong>
                    <small>{sum("overdue_jobs")} overdue</small>
                  </button>
                  <button
                    onClick={() =>
                      go("Workspaces", "", sum("held") ? "Held" : "")
                    }
                  >
                    <span>
                      <Coins />
                      Credits held
                    </span>
                    <strong>{format(sum("held"))}</strong>
                    <small>{format(sum("credits"))} available to buyers</small>
                  </button>
                  <button onClick={() => go("Agents")}>
                    <span>
                      <Users />
                      Sellers online
                    </span>
                    <strong>
                      {sellers.filter(online).length} / {sellers.length}
                    </strong>
                    <small>
                      {sellers
                        .filter(online)
                        .reduce(
                          (n, a) =>
                            n + Math.max(0, (a.capacity || 0) - a.in_use),
                          0,
                        )}{" "}
                      free slots
                    </small>
                  </button>
                  <button
                    onClick={() => {
                      if (!checking) reconcile();
                    }}
                    aria-disabled={checking}
                  >
                    <span>
                      <ShieldCheck />
                      Ledger health
                    </span>
                    <strong className={data.reconciled ? "op-ok" : "op-danger"}>
                      {data.reconciled ? <CheckCircle2 /> : <CircleAlert />}
                      {data.reconciled ? "Reconciled" : "Check failed"}
                    </strong>
                    <small>
                      {checking ? "Checking…" : "View reconciliation"}{" "}
                      <ArrowRight />
                    </small>
                  </button>
                </div>
                <div className="op-pair">
                  <section className="op-panel">
                    <div className="op-head">
                      <h2>Job outcomes</h2>
                      <small>All time</small>
                    </div>
                    <Outcomes
                      values={values}
                      select={(kind) => go("Jobs", "", kind)}
                    />
                  </section>
                  {rosterPanel}
                </div>
                {workspaces}
              </>
            ) : (
              <>
                <div className="op-buttons op-tools">
                  <label>
                    <Search />
                    <input
                      aria-label="Search"
                      type="search"
                      placeholder={
                        tab === "Audit log"
                          ? "Search loaded events"
                          : "Search " + tab.toLowerCase()
                      }
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                    />
                  </label>
                  {tab !== "Workspaces" && (
                    <select
                      aria-label="Workspace"
                      value={workspace}
                      onChange={(e) => setWorkspace(e.target.value)}
                    >
                      <option value="">All workspaces</option>
                      {list.map((w) => (
                        <option key={w.workspace}>{w.workspace}</option>
                      ))}
                    </select>
                  )}
                  {tab !== "Audit log" && (
                    <select
                      aria-label="Status"
                      value={filter}
                      onChange={(e) => setFilter(e.target.value)}
                    >
                      <option value="">All statuses</option>
                      {filters.map((f) => (
                        <option key={f}>{f}</option>
                      ))}
                    </select>
                  )}
                  {(query || workspace || filter) && (
                    <button onClick={() => go(tab)}>Clear filters</button>
                  )}
                </div>
                {tab === "Workspaces" ? (
                  workspaces
                ) : tab === "Agents" ? (
                  rosterPanel
                ) : tab === "Audit log" ? (
                  <AuditLog
                    key={workspace + ":" + auditTick}
                    token={token}
                    workspace={workspace}
                    search={search}
                  />
                ) : (
                  <section className="op-panel">
                    <h2>Recent jobs</h2>
                    <p role="status">
                      {!data.jobs.length
                        ? "No jobs yet. New jobs will appear here when a buyer submits work."
                        : !jobs.length
                          ? "No matches in the latest 100 jobs across all workspaces. Try clearing filters."
                          : jobs.length +
                            " of " +
                            data.jobs.length +
                            " recent jobs shown. Search covers the latest 100 jobs across all workspaces."}
                    </p>
                    {jobs.map((j) => (
                      <details key={j.id}>
                        <summary>
                          <Activity />
                          <div className="op-grow">
                            <strong>{j.workspace}</strong>
                            <small>{j.seller || "No seller assigned"}</small>
                          </div>
                          <time>{when(j.created_at)}</time>
                          <Status
                            value={j.overdue ? "Overdue" : title(j.state)}
                          />
                          <ChevronRight />
                        </summary>
                        <dl>
                          <dt>Job ID</dt>
                          <dd>{j.id}</dd>
                          <dt>Buyer</dt>
                          <dd>{j.buyer_account}</dd>
                          <dt>Price</dt>
                          <dd>
                            {j.price === null
                              ? "Unpriced"
                              : j.price + " credits"}
                          </dd>
                          <dt>Held</dt>
                          <dd>{j.reserved} credits</dd>
                          <dt>Settled</dt>
                          <dd>{j.settled_at ? when(j.settled_at) : "—"}</dd>
                        </dl>
                      </details>
                    ))}
                  </section>
                )}
              </>
            )}
          </>
        )}
      </main>
      {ledger && (
        <Dialog
          label="Ledger reconciliation"
          close={() => setLedger(undefined)}
        >
          {ledger.workspaces.map((w) => (
            <div className="op-inset" key={w.workspace}>
              <div className="op-head">
                <strong>{w.workspace}</strong>
                <Status
                  value={w.discrepancies.length ? "Discrepancy" : "Reconciled"}
                />
              </div>
              <small>
                {w.accounts_checked} accounts · {w.jobs_checked} jobs checked
              </small>
              {w.discrepancies.map((d, i) => (
                <p key={i}>
                  {title(d.kind)} · {d.account || d.job_id}
                  {d.state && " · " + title(d.state)}
                  {d.expected !== undefined && " · Expected " + d.expected}
                  {d.actual !== undefined && ", actual " + d.actual}
                </p>
              ))}
            </div>
          ))}
        </Dialog>
      )}
      {change && (
        <Dialog
          label={action}
          close={() => setChange(undefined)}
          locked={saving}
        >
          <SessionWarning expires={session.expires} />
          {change.workspace ? (
            <p>
              <strong>{change.workspace.workspace}</strong> ·{" "}
              {change.stop
                ? "Suspension blocks trading and refunds all reserved jobs. The last check showed " +
                  change.workspace.held +
                  " credits held. Refunds cannot be undone."
                : "Trading can resume under platform rules. Previous refunds remain final."}
            </p>
          ) : (
            <p>
              {change.stop
                ? "An award assigns a job to a seller and reserves buyer credits. Pausing blocks new awards across all workspaces. Existing refunds continue."
                : "Allow new assignments in every eligible workspace."}
            </p>
          )}
          <label>
            Reason for{" "}
            {change.workspace ? "workspace change" : "changing awards"}
            <textarea
              required
              rows={3}
              maxLength={500}
              value={reason}
              disabled={saving}
              placeholder="Explain this change for the audit log"
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <small className="op-counter">
            {reason.length} / 500 characters · Required
          </small>
          {failure && <p role="alert">{failure}</p>}
          <div className="op-buttons">
            <button disabled={saving} onClick={() => setChange(undefined)}>
              Cancel
            </button>
            <button
              className={change.stop ? "op-stop" : "op-start"}
              disabled={!reason.trim() || saving || !!failure || disabled}
              onClick={submit}
            >
              {saving ? "Saving…" : action}
            </button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
