import { useState, useEffect, useRef, FormEvent } from "react";
import { FileText, History, Radio, Receipt, ShieldCheck } from "lucide-react";
import { Remaining } from "./Seller";
import "./gateway.css";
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
  awards_paused?: boolean;
  workspace_suspended?: boolean;
  invoices: string[];
  uploads?: { id: string; purge_at: string }[];
  jobs: Job[];
  sellers: { id: string; quote: number; eta: number; capacity: number }[];
};
import { strategies } from "./compare";
const stages = {
  review_required: "Waiting for workspace owner review",
  quotes: "Waiting for seller quotes",
  counter: "Waiting for a seller to accept or decline the counteroffer",
  acknowledgement: "Waiting for the selected seller to acknowledge the award",
  delivery: "Award acknowledged. Waiting for the seller’s result",
  processing: "Seller reports processing the assigned invoice",
  worker_due:
    "The response window closed. Waiting for the exchange to continue matching",
  refund_due: "Deadline passed. Waiting for the exchange to refund the reserve",
  closed: "Settlement updated. Refreshing the receipt",
};
type Details = Order & {
  stage?: keyof typeof stages;
  attempt_no?: number;
  previous_job?: string;
  next_job?: string;
  next_action?: string;
  deadline: string;
  ranking?: {
    id: string;
    score: number;
    paid: number;
    samples: number;
    mean_ms?: number;
  }[];
  review_until?: string;
  offers: { id: string; quote: number; eta: number }[];
  offer_reasons?: Record<string, string>;
  id: string;
  transfers: number[];
  assignment_id: string | null;
  state: string;
  reason: string | null;
  price: number | null;
  seller: string | null;
  fields?: Record<string, string | number>;
};
type Order = {
  max_attempts?: number;
  routing?: keyof typeof strategies;
  weights?: { quality: number; cost: number; speed: number } | null;
  verification?: string;
  invoice_id: string;
  budget: number;
  deadline_seconds: number;
};
type Pending = { id: string; data: Order };
// A definitive rejection allows editing. A lost response must retry the same ID.
class OrderRejected extends Error {}
class AuthError extends Error {}
const MIN_UPLOAD_RETENTION_MS = 20 * 60 * 1000;
const isUploadUsable = (u?: { purge_at: string }) =>
  !!u && Date.parse(u.purge_at) > Date.now() + MIN_UPLOAD_RETENTION_MS;

export default function Buyer({
  token,
  logout,
  preview,
  visible = true,
}: {
  visible?: boolean;
  token?: string;
  logout: () => void;
  preview?: (path: string, body?: object) => unknown;
}) {
  const [review, setReview] = useState(false);
  const [invoice, setInvoice] = useState("");
  const [uploadError, setUploadError] = useState("");
  const [data, setData] = useState<Workspace>();
  const [selected, select] = useState("");
  const [detail, setDetail] = useState<Details>();
  const [status, setStatus] = useState("Connecting…");
  const [error, setError] = useState("");
  const [strategy, setStrategy] =
    useState<keyof typeof strategies>("best_value");
  const [pending, setPending] = useState<Pending>();
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false);
  const mutationVersion = useRef(0);
  async function api(path: string, body?: object) {
    if (preview) return preview(path, body);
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
      if (
        path === "message:send" &&
        [400, 403, 404, 409, 422].includes(response.status)
      ) {
        const result = await response.json().catch(() => null);
        if (
          response.status === 403 &&
          result?.detail === "Active workspace permission required"
        ) {
          setData(undefined);
          setDetail(undefined);
          throw new AuthError(
            "Buyer access denied. Reconnect with an active key.",
          );
        }
        throw new OrderRejected(
          typeof result?.detail === "string"
            ? result.detail
            : "Order rejected. Check the invoice, budget and deadline.",
        );
      }
      if ([401, 403].includes(response.status)) {
        setData(undefined);
        setDetail(undefined);
        throw new AuthError(
          "Buyer access denied. Reconnect with an active key.",
        );
      }
      throw Error("Gateway returned " + response.status);
    }
    return response.json();
  }
  useEffect(() => {
    if (!visible) return;
    let active = true;
    let timer: number;
    async function refresh() {
      let stop = false;
      const startedVersion = mutationVersion.current;
      try {
        const snapshot: Workspace = await api("workspace");
        if (!active) return;
        setData((current) =>
          mutationVersion.current === startedVersion
            ? snapshot
            : { ...snapshot, uploads: current?.uploads ?? snapshot.uploads },
        );
        const id = selected || snapshot.jobs[0]?.id;
        if (id) {
          const receipt = await api("jobs/" + id + "/receipt");
          const task = await api("tasks/" + id);
          if (active)
            setDetail({
              ...receipt,
              ...task.metadata,
              fields: task?.artifacts?.[0]?.parts?.[0]?.data,
            });
        }
        if (active) setStatus("");
      } catch (err) {
        if (active) {
          setStatus((err as Error).message);
          if (err instanceof AuthError) stop = true;
        }
      }
      if (active && !stop)
        timer = window.setTimeout(refresh, preview ? 300 : 1500);
    }
    refresh();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [selected, token, visible]);
  async function changeDocument(file?: File) {
    setBusy(true);
    setUploadError("");
    mutationVersion.current += 1;
    try {
      if (file && (!file.size || file.size > 2097152))
        throw Error("Choose a nonempty file up to 2 MiB.");
      const normalizedMime =
        file && file.type && file.type !== "application/octet-stream"
          ? file.type
          : file?.name.toLowerCase().endsWith(".pdf")
            ? "application/pdf"
            : "text/plain";
      const response = await fetch(
        "/api/documents" + (file ? "" : "/" + encodeURIComponent(invoice)),
        {
          method: file ? "POST" : "DELETE",
          headers: {
            Authorization: "Bearer " + token,
            "A2A-Version": "1.0",
            ...(file && {
              "Content-Type": normalizedMime,
              "X-Approved-Redacted": "yes",
            }),
          },
          body: file,
        },
      );
      const result = await response.json().catch(() => null);
      if (!response.ok || !result)
        throw Error(
          typeof result?.detail === "string"
            ? result.detail
            : response.status === 413
              ? "Upload too large. Choose a smaller file."
              : "Document request failed (" +
                response.status +
                "). Please retry.",
        );
      mutationVersion.current += 1;
      if (!file) setDetail(undefined);
      setData(
        (current) =>
          current && {
            ...current,
            uploads: file
              ? [
                  result,
                  ...(current.uploads ?? []).filter((u) => u.id !== result.id),
                ]
              : current.uploads?.filter((u) => u.id !== invoice),
          },
      );
      setInvoice(file ? result.id : "");
      return true;
    } catch (err) {
      setUploadError((err as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const weights =
      strategy === "custom"
        ? {
            quality: Number(form.get("quality")),
            cost: Number(form.get("cost")),
            speed: Number(form.get("speed")),
          }
        : undefined;
    if (
      !pending &&
      weights &&
      weights.quality + weights.cost + weights.speed !== 100
    ) {
      setError("Quality, cost and speed must total 100%.");
      return;
    }
    if (!pending && invoice && form.get("invoice") !== invoice) return;
    const order = pending ?? {
      id: crypto.randomUUID(),
      data: {
        ...(!preview && {
          routing: strategy,
          ...(!upload &&
            !review &&
            Number(form.get("attempts")) > 1 && {
              max_attempts: Number(form.get("attempts")),
            }),
          weights,
          verification: upload ? "review" : String(form.get("verification")),
        }),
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
      if (err instanceof OrderRejected) {
        setPending(undefined);
        setError(err.message);
      } else {
        setError((err as Error).message + " · Retry uses the same request ID.");
      }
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
  const upload = data.uploads?.find((u) => u.id === invoice);
  const uploadExpired = !!upload && !isUploadUsable(upload);
  const dailyLimit = data.spent >= data.daily;
  const unavailable = invoice.startsWith("upload-") && !isUploadUsable(upload);
  const halted = !!data.awards_paused || !!data.workspace_suspended;
  const cannotStart =
    unavailable || data.paused || halted || dailyLimit || !data.sellers.length;
  return (
    <>
      <div className="title">
        <div>
          <h1>Invoice marketplace</h1>
          <p>
            {data.account} ·{" "}
            {preview ? "Synthetic invoices" : "Invoice extraction"} · Simulated
            credits
          </p>
        </div>
        <div className="cash">
          Available <strong>{data.credits} cr</strong> Held{" "}
          <strong>{data.held} cr</strong>
        </div>
      </div>
      {halted && (
        <p role="alert" aria-live="assertive">
          {data.awards_paused
            ? "New awards are paused by the operator. Active refunds continue."
            : "This workspace is suspended by the operator. Active refunds continue."}
        </p>
      )}
      {status && (
        <p role="alert" aria-live="polite">
          {status}
        </p>
      )}
      <div className="grid">
        <div className="stack">
          {!preview && (
            <details className="card upload">
              <summary>Upload a redacted invoice</summary>
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  const form = e.currentTarget;
                  const file = new FormData(form).get("file");
                  if (file instanceof File) {
                    if (await changeDocument(file)) form.reset();
                  }
                }}
              >
                <p>
                  UTF-8 text or searchable PDF · Up to 5 pages, 2 MiB and 32 KiB
                  of text. Scans require OCR before upload.
                </p>
                <p>
                  The assigned seller can read the text. The owner reviews the
                  delivery before payment. The exchange schedules text and
                  result deletion after 24 hours.
                </p>
                <label>
                  Invoice file
                  <input
                    type="file"
                    name="file"
                    accept=".txt,.pdf"
                    required
                    disabled={busy || !!pending}
                  />
                </label>
                <label>
                  <input type="checkbox" required /> I have approval to share
                  this redacted invoice with eligible sellers and their
                  providers.
                </label>
                <button className="trade-action" disabled={busy || !!pending}>
                  Upload invoice
                </button>
              </form>
            </details>
          )}
          {uploadError && <p role="alert">{uploadError}</p>}
          <form className="card" onSubmit={submit}>
            <h2>
              <FileText />
              New assignment
            </h2>
            <label>
              Invoice
              <select
                name="invoice"
                value={invoice || data.invoices[0]}
                onChange={(e) => {
                  setInvoice(e.target.value);
                  setUploadError("");
                }}
                disabled={!!pending || busy}
              >
                {unavailable && !upload && (
                  <option value={invoice}>
                    Upload unavailable · choose another
                  </option>
                )}
                {data.uploads?.map((u) => (
                  <option key={u.id} value={u.id}>
                    Upload · {u.id.slice(7, 15)}
                    {isUploadUsable(u) ? "" : " (expiring soon)"}
                  </option>
                ))}
                {data.invoices.map((i) => (
                  <option key={i}>{i}</option>
                ))}
              </select>
            </label>
            {upload && (
              <>
                <p>
                  {uploadExpired
                    ? "Less than 20 minutes remain before scheduled removal. Delete this upload or choose another invoice."
                    : `Removal scheduled for ${new Date(upload.purge_at).toLocaleString()}. Use a seller that supports this format.`}
                </p>
                <button
                  type="button"
                  className="trade-action"
                  disabled={busy || !!pending}
                  onClick={() => {
                    if (
                      window.confirm(
                        "Delete this invoice and all its extracted results? Settled transfers will remain.",
                      )
                    )
                      void changeDocument();
                  }}
                >
                  Delete upload
                </button>
              </>
            )}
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
            {!preview && (
              <>
                <label>
                  Seller selection
                  <select
                    name="routing"
                    value={strategy}
                    disabled={!!pending}
                    onChange={(e) =>
                      setStrategy(e.target.value as keyof typeof strategies)
                    }
                  >
                    {Object.entries(strategies).map(([key, label]) => (
                      <option key={key} value={key}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                {strategy === "best_value" && (
                  <p>60% quality · 30% cost · 10% speed</p>
                )}
                {strategy === "custom" &&
                  Object.entries({ quality: 60, cost: 30, speed: 10 }).map(
                    ([key, value]) => (
                      <label key={key}>
                        {key[0].toUpperCase() + key.slice(1)} (%)
                        <input
                          className="num"
                          type="number"
                          name={key}
                          defaultValue={value}
                          min="0"
                          max="100"
                          required
                          disabled={!!pending}
                        />
                      </label>
                    ),
                  )}
                {["custom", "best_value", "highest_quality"].includes(
                  strategy,
                ) && (
                  <p>
                    Quality estimates the chance of payment from prior awards.
                    New sellers start at 50%.
                  </p>
                )}
                {!upload && !review && (
                  <label>
                    If verification fails
                    <select name="attempts" disabled={!!pending}>
                      <option value="1">Refund and stop</option>
                      <option value="2">Refund and try one other seller</option>
                      <option value="3">
                        Refund and try up to two other sellers
                      </option>
                    </select>
                    <small>
                      Retries share the original deadline and credit cap.
                    </small>
                  </label>
                )}
                {upload ? (
                  <p>Owner review required · 15 minutes</p>
                ) : (
                  <label>
                    Verification
                    <select
                      name="verification"
                      disabled={!!pending}
                      value={review ? "review" : "answer_key"}
                      onChange={(e) => setReview(e.target.value === "review")}
                    >
                      <option value="answer_key">Exact answer check</option>
                      <option value="review">
                        Exact check + owner review (15 min)
                      </option>
                    </select>
                  </label>
                )}
              </>
            )}
            <button
              className="post"
              disabled={busy || (!pending && cannotStart)}
            >
              {pending
                ? "Retry request"
                : data.paused
                  ? "Spending paused"
                  : dailyLimit
                    ? "Daily limit reached"
                    : "Post job"}
            </button>
            <p>
              {data.per_job} cr per job · {data.spent} of {data.daily} cr used{" "}
              {preview ? "in this tab" : "today (UTC)"}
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
                <strong>{s.id.split(":").at(-1)}</strong>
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
                <p>
                  {detail.reason ??
                    (detail.stage && stages[detail.stage]) ??
                    "Waiting for the next agent response."}
                </p>
                {detail.attempt_no && (
                  <>
                    <p>
                      Attempt {detail.attempt_no} of {detail.max_attempts}
                    </p>
                    {detail.previous_job && (
                      <button
                        className="trade-action"
                        onClick={() => select(detail.previous_job!)}
                      >
                        View previous refund
                      </button>
                    )}
                    {detail.next_job && (
                      <button
                        className="trade-action"
                        onClick={() => select(detail.next_job!)}
                      >
                        View next attempt
                      </button>
                    )}
                  </>
                )}
                {detail.routing && (
                  <p>Seller selection · {strategies[detail.routing]}</p>
                )}
                {detail.state === "RESERVED" && detail.review_until && (
                  <p>
                    Owner review · <Remaining deadline={detail.review_until} />.
                    If the owner takes no action, the exchange refunds the
                    buyer.
                  </p>
                )}
                {!detail.review_until &&
                  ["OPEN", "RESERVED"].includes(detail.state) && (
                    <p>
                      {detail.next_action &&
                        detail.next_action !== detail.deadline && (
                          <>
                            Response window ·{" "}
                            <Remaining deadline={detail.next_action} /> ·{" "}
                          </>
                        )}
                      Job deadline · <Remaining deadline={detail.deadline} />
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
                {!detail.review_until && detail.state === "RESERVED" && (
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
                        {b.id} · {b.quote} cr · {b.eta}s
                        {detail.offer_reasons?.[b.id]
                          ? " · " + detail.offer_reasons[b.id]
                          : ""}
                      </p>
                    ))}
                    {detail.ranking?.map((r) => (
                      <p key={r.id}>
                        {r.id} · score {r.score.toFixed(2)} · {r.paid} paid out
                        of {r.samples} prior awards
                        {r.mean_ms != null &&
                          ` · ${(r.mean_ms / 1000).toFixed(2)}s average delivery`}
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
                {!detail.next_job &&
                  !["OPEN", "RESERVED"].includes(detail.state) && (
                    <button
                      className="trade-action"
                      disabled={
                        busy ||
                        !!pending ||
                        cannotStart ||
                        (detail.invoice_id.startsWith("upload-") &&
                          !isUploadUsable(
                            data.uploads?.find(
                              (u) => u.id === detail.invoice_id,
                            ),
                          )) ||
                        detail.budget > data.per_job
                      }
                      onClick={() =>
                        postOrder({
                          id: crypto.randomUUID(),
                          data: {
                            routing: detail.routing,
                            max_attempts: detail.max_attempts,
                            weights: detail.weights,
                            verification: detail.verification,
                            invoice_id: detail.invoice_id,
                            budget: detail.budget,
                            deadline_seconds: detail.deadline_seconds,
                          },
                        })
                      }
                    >
                      {detail.budget > data.per_job
                        ? "Replay exceeds current per-job limit"
                        : `Replay as new job · ${detail.budget} cr cap`}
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
                  <strong>
                    {j.invoice_id.startsWith("upload-")
                      ? j.invoice_id.slice(0, 15)
                      : j.invoice_id}
                  </strong>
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
