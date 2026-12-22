import { useState, useEffect, FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowLeftRight,
  FileText,
  Radio,
  History,
  Receipt,
  ShieldCheck,
} from "lucide-react";
import "@fontsource-variable/inter";
import "./style.css";
import "./gateway.css";
import Seller, { Remaining } from "./Seller";

type Job = {
  id: string;
  invoice_id: string;
  state: string;
  seller: string | null;
  price: number | null;
  reason: string | null;
  budget: number;
  deadline_seconds: number;
};
type Workspace = {
  account: string;
  credits: number;
  held: number;
  spent: number;
  daily: number;
  per_job: number;
  paused: boolean;
  invoices: string[];
  jobs: Job[];
  sellers: { id: string; quote: number; eta: number; capacity: number }[];
};
type Details = Order & {
  deadline: string;
  offers: { id: string; quote: number; eta: number; reason: string }[];
  id: string;
  transfers: number[];
  assignment_id: string | null;
  state: string;
  reason: string | null;
  price: number | null;
  seller: string | null;
  fields?: Record<string, string | number>;
};
type Order = { invoice_id: string; budget: number; deadline_seconds: number };
type Pending = { id: string; data: Order };
function Gateway() {
  const [role, setRole] = useState("Buyer");
  const [token, connect] = useState("");
  return (
    <main className="wrap gateway">
      <div className="bar">
        <div className="brand">
          <i>
            <ArrowLeftRight />
          </i>
          A2A Exchange
        </div>
        {token ? (
          <button onClick={() => connect("")}>Disconnect</button>
        ) : (
          <span>Local sandbox</span>
        )}
      </div>
      {token ? (
        role === "Seller" ? (
          <Seller token={token} />
        ) : (
          <Buyer token={token} logout={() => connect("")} />
        )
      ) : (
        <form
          className="card access"
          onSubmit={(e) => {
            e.preventDefault();
            connect(String(new FormData(e.currentTarget).get("token")).trim());
          }}
        >
          <h1>{role} workspace</h1>
          <label>
            Workspace role
            <select value={role} onChange={(e) => setRole(e.target.value)}>
              <option>Buyer</option>
              <option>Seller</option>
            </select>
          </label>
          <p>
            Connect to the local agent gateway. Your key stays in this tab until
            you disconnect or refresh.
          </p>
          <label>
            {role} key
            <input
              className="num"
              name="token"
              type="password"
              required
              autoComplete="off"
            />
          </label>
          <button className="post">Connect</button>
        </form>
      )}
    </main>
  );
}

function Buyer({ token, logout }: { token: string; logout: () => void }) {
  const [data, setData] = useState<Workspace>();
  const [selected, select] = useState("");
  const [detail, setDetail] = useState<Details>();
  const [status, setStatus] = useState("Connecting…");
  const [error, setError] = useState("");
  const [pending, setPending] = useState<Pending>();
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false);
  async function api(path: string, body?: object) {
    const response = await fetch("/api/" + path, {
      cache: "no-store",
      method: body ? "POST" : "GET",
      headers: {
        Authorization: "Bearer " + token,
        "A2A-Version": "1.0",
        "Content-Type": "application/a2a+json",
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!response.ok) {
      if ([401, 403].includes(response.status)) {
        setData(undefined);
        setDetail(undefined);
        throw Error("Buyer access denied. Reconnect with an active key.");
      }
      throw Error("Gateway returned " + response.status);
    }
    return response.json();
  }
  useEffect(() => {
    let active = true;
    let timer: number;
    async function refresh() {
      try {
        const snapshot: Workspace = await api("workspace");
        if (!active) return;
        setData(snapshot);
        const id = selected || snapshot.jobs[0]?.id;
        if (id) {
          const receipt = await api("jobs/" + id + "/receipt");
          const task = await api("tasks/" + id);
          if (active)
            setDetail({
              ...receipt,
              ...task.metadata,
              fields: task?.artifacts?.[0].parts[0].data,
            });
        }
        if (active) setStatus("");
      } catch (err) {
        if (active) setStatus((err as Error).message);
      }
      if (active) timer = window.setTimeout(refresh, 1500);
    }
    refresh();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [selected, token]);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const order = pending ?? {
      id: crypto.randomUUID(),
      data: {
        invoice_id: String(form.get("invoice")),
        budget: Number(form.get("budget")),
        deadline_seconds: Number(form.get("deadline")),
      },
    };
    await postOrder(order);
  }
  async function cancelJob(id: string) {
    setBusy(true);
    setError("");
    try {
      await api("tasks/" + id + "/cancel", {});
      setDetail((d) =>
        d?.id === id
          ? { ...d, state: "CANCELED", reason: "Canceled before reservation" }
          : d,
      );
    } catch (err) {
      setError(
        (err as Error).message.includes("409")
          ? "The job is already awarded or closed."
          : (err as Error).message,
      );
    } finally {
      setBusy(false);
    }
  }
  async function postOrder(order: Pending) {
    setPending(order);
    setBusy(true);
    setError("");
    try {
      const result = await api("message:send", {
        message: {
          role: "ROLE_USER",
          messageId: order.id,
          parts: [{ data: order.data }],
        },
        configuration: { returnImmediately: true },
      });
      setDetail(undefined);
      select(result.task.id);
      setPending(undefined);
    } catch (err) {
      setError((err as Error).message + " · Retry uses the same request ID.");
    } finally {
      setBusy(false);
    }
  }
  if (!data)
    return (
      <section className="card">
        <p role="status">{status}</p>
        <button onClick={logout}>Back to sign in</button>
      </section>
    );
  return (
    <>
      <div className="title">
        <div>
          <h1>Invoice marketplace</h1>
          <p>{data.account} · Synthetic invoices · Simulated credits</p>
        </div>
        <div className="cash">
          Available <strong>{data.credits} cr</strong> Held{" "}
          <strong>{data.held} cr</strong>
        </div>
      </div>
      {status && <p role="alert">{status}</p>}
      <div className="grid">
        <div className="stack">
          <form className="card" onSubmit={submit}>
            <h2>
              <FileText />
              New assignment
            </h2>
            <label>
              Invoice
              <select name="invoice" disabled={!!pending}>
                {data.invoices.map((i) => (
                  <option key={i}>{i}</option>
                ))}
              </select>
            </label>
            <div className="pair">
              <label>
                Budget (cr)
                <input
                  className="num"
                  name="budget"
                  type="number"
                  min="1"
                  max={data.per_job}
                  defaultValue={Math.min(10, data.per_job)}
                  disabled={!!pending}
                  required
                />
              </label>
              <label>
                Deadline (sec)
                <input
                  className="num"
                  name="deadline"
                  type="number"
                  min="1"
                  max="300"
                  defaultValue="30"
                  disabled={!!pending}
                  required
                />
              </label>
            </div>
            <button
              className="post"
              disabled={
                busy || data.paused || (!pending && !data.sellers.length)
              }
            >
              {data.paused
                ? "Spending paused"
                : pending
                  ? "Retry request"
                  : "Post job"}
            </button>
            <p>
              {data.per_job} cr per job · {data.spent} of {data.daily} cr used
              today (UTC)
            </p>
            {error && <p role="alert">{error}</p>}
          </form>
          <section className="card">
            <h2>
              <Radio />
              Available sellers
            </h2>
            {data.sellers.map((s) => (
              <div className="item" key={s.id}>
                <strong>{s.id.split(":")[1]}</strong>
                <span>
                  {s.quote} cr · {s.eta}s
                </span>
              </div>
            ))}
            {!data.sellers.length && (
              <p>Waiting for an available seller to check in.</p>
            )}
          </section>
        </div>
        <div className="stack">
          <section className="card">
            <h2>
              <Receipt />
              Job receipt
            </h2>
            {detail ? (
              <>
                <div className="item">
                  <strong>{detail.state}</strong>
                  <span>
                    {detail.seller ??
                      (detail.state === "OPEN"
                        ? "Awaiting award"
                        : "No award")}{" "}
                    {detail.price && "· " + detail.price + " cr"}
                  </span>
                </div>
                <p>{detail.reason ?? "Waiting for the next agent response."}</p>
                {["OPEN", "RESERVED"].includes(detail.state) && (
                  <p>
                    <Remaining deadline={detail.deadline} />
                  </p>
                )}
                {detail.state === "OPEN" && (
                  <button
                    className="trade-action"
                    disabled={busy}
                    onClick={() => cancelJob(detail.id)}
                  >
                    Cancel job
                  </button>
                )}
                {detail.state === "RESERVED" && (
                  <p>
                    Binding deadline{" "}
                    {new Date(detail.deadline).toLocaleString()}
                  </p>
                )}
                {detail.offers.length > 0 && (
                  <details className="offers">
                    <summary>Offers ({detail.offers.length})</summary>
                    {detail.offers.map((b) => (
                      <p key={b.id}>
                        {b.id} · {b.quote} cr · {b.eta}s · {b.reason}
                      </p>
                    ))}
                  </details>
                )}
                {detail.fields && (
                  <div className="verified">
                    <ShieldCheck /> {detail.fields.vendor} ·{" "}
                    {detail.fields.invoice_id} · {detail.fields.total_cents}{" "}
                    cents
                  </div>
                )}
                <p>Job {detail.id}</p>
                <p>Transfer IDs {detail.transfers.join(", ") || "—"}</p>
                {!["OPEN", "RESERVED"].includes(detail.state) && (
                  <button
                    className="trade-action"
                    disabled={
                      busy || !!pending || data.paused || !data.sellers.length
                    }
                    onClick={() =>
                      postOrder({
                        id: crypto.randomUUID(),
                        data: {
                          invoice_id: detail.invoice_id,
                          budget: detail.budget,
                          deadline_seconds: detail.deadline_seconds,
                        },
                      })
                    }
                  >
                    Replay as new job · {detail.budget} cr cap
                  </button>
                )}
              </>
            ) : (
              <p>Select a job to see its settlement and verified result.</p>
            )}
          </section>
          <section className="card">
            <h2>
              <History />
              Recent jobs
            </h2>
            {!data.jobs.length && <p>New jobs will appear here.</p>}
            {!!data.jobs.length && (
              <select
                aria-label="Filter by outcome"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              >
                <option value="">All outcomes</option>
                {[
                  ...new Set(
                    data.jobs
                      .map((j) => j.state)
                      .concat(filter ? [filter] : []),
                  ),
                ].map((state) => (
                  <option key={state}>{state}</option>
                ))}
              </select>
            )}
            {data.jobs
              .filter((j) => !filter || j.state === filter)
              .map((j) => (
                <button
                  key={j.id}
                  className={"item " + (j.id === detail?.id ? "picked" : "")}
                  onClick={() => {
                    if (selected !== j.id) {
                      setDetail(undefined);
                      select(j.id);
                    }
                  }}
                >
                  <strong>{j.invoice_id}</strong>
                  <span>{j.id.slice(0, 8)}</span>
                  <span>
                    {j.budget} cr · {j.deadline_seconds}s
                  </span>
                  {j.state}
                </button>
              ))}
          </section>
        </div>
      </div>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<Gateway />);
