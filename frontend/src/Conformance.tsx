import { adminRequest, ReauthenticationRequired } from "./adminRequest";
import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Circle,
  Download,
  FlaskConical,
  XCircle,
} from "lucide-react";
import { Remaining } from "./Seller";
import "./conformance.css";

type Props = { token: string; account: string; budget: number };
type Receipt = {
  id: string;
  state: string;
  seller: string | null;
  price: number | null;
  transfers: number[];
  sha256: string;
  unit: string;
};
type Probe = {
  id: string;
  account: string;
  budget: number;
  state: string;
  reason: string | null;
  deadline_at: string;
  steps: { name: string; status: "passed" | "pending" | "failed" }[];
  receipt: Receipt | null;
};

const icons = { passed: CheckCircle2, pending: Circle, failed: XCircle };

function download(receipt: Receipt) {
  const blob = new Blob([JSON.stringify(receipt, null, 2)], {
    type: "application/json",
  });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `receipt-${receipt.id}.json`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function Report({ job }: { job: Probe }) {
  const { state, steps, receipt } = job;
  const active = state === "OPEN" || state === "RESERVED";
  return (
    <div className="probe-report">
      <div>
        <div className="probe-state">
          <strong
            aria-live="polite"
            className={active ? "" : state === "PAID" ? "good" : "urgent"}
          >
            {active
              ? "Testing seller"
              : state === "PAID"
                ? "Trade verified"
                : "Test ended · " + state.toLowerCase()}
          </strong>
          {active && <Remaining deadline={job.deadline_at} />}
        </div>
        {job.reason && <p>{job.reason}</p>}
        <ol aria-label="Conformance checks">
          {steps.map(({ name, status }) => {
            const Icon = icons[status];
            return (
              <li key={name} className={`probe-${status}`}>
                <Icon size={16} aria-hidden="true" />
                {name}
                <span>{status}</span>
              </li>
            );
          })}
        </ol>
      </div>
      {receipt && !active && (
        <div className="probe-receipt">
          <h3>Trade receipt</h3>
          <dl>
            <dt>Job</dt>
            <dd>{receipt.id}</dd>
            <dt>Seller</dt>
            <dd>{receipt.seller ?? "No award"}</dd>
            <dt>Outcome</dt>
            <dd>
              {receipt.state}{" "}
              {receipt.price !== null && `· ${receipt.price} simulated credits`}
            </dd>
            <dt>Transfer IDs</dt>
            <dd>{receipt.transfers.join(", ") || "None"}</dd>
            <dt>SHA-256</dt>
            <dd>
              <code>{receipt.sha256}</code>
            </dd>
          </dl>
          <button
            type="button"
            className="trade-action"
            onClick={() => download(receipt)}
          >
            <Download size={15} /> Download receipt JSON
          </button>
        </div>
      )}
    </div>
  );
}

type Run = {
  order?: { request_id: string; budget: number };
  job?: Probe;
  submitting?: boolean;
  error?: string;
};

export default function Conformance({ token, account, budget }: Props) {
  // Keep pending request IDs per seller in memory across selection changes.
  const [runs, setRuns] = useState<Record<string, Run>>({});
  const run = runs[account];
  const { order, job, submitting, error } = run ?? {};
  const active = job?.state === "OPEN" || job?.state === "RESERVED";
  const cap = order?.budget ?? (active ? job.budget : budget);

  function remember(next: Run) {
    setRuns((all) => ({ ...all, [account]: next }));
  }

  useEffect(() => {
    if (!job || !active || error) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch("/api/developer/probes/" + job.id, {
          headers: {
            "Exchange-Version": "1",
            Authorization: "Bearer " + token,
          },
          cache: "no-store",
          signal: AbortSignal.any([
            controller.signal,
            AbortSignal.timeout(15000),
          ]),
        });
        if (!response.ok) throw Error();
        const update: Probe = await response.json();
        if (!controller.signal.aborted) remember({ job: update });
      } catch {
        if (!controller.signal.aborted)
          remember({
            job,
            error: "Could not refresh the job. Retry to check the same trade.",
          });
      }
    }, 1000);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [job, active, token, account, error]);

  async function start() {
    if (active) {
      remember({ job }); // Clear the error and resume polling without another POST.
      return;
    }
    const request = order ?? { request_id: crypto.randomUUID(), budget };
    remember({ order: request, submitting: true });
    try {
      const response = await adminRequest("/api/developer/probes", {
        method: "POST",
        headers: {
          Authorization: "Bearer " + token,
          "Exchange-Version": "1",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ account, ...request }),
        cache: "no-store",
        signal: AbortSignal.timeout(15000),
      });
      if (!response.ok) {
        const { detail, code, correlation_id } =
          (await response.json().catch(() => null)) ?? {};
        const reference =
          code && correlation_id ? ` (${code} · ${correlation_id})` : "";
        const rejected = [400, 401, 403, 404, 409, 422].includes(
          response.status,
        );
        remember({
          order: rejected ? undefined : request,
          error:
            (typeof detail === "string"
              ? detail
              : `Test request failed (${response.status}).`) + reference,
        });
        return;
      }
      remember({ job: await response.json() });
    } catch (error) {
      if (error instanceof ReauthenticationRequired) {
        // Only a previous unanswered attempt needs its idempotency key.
        remember({
          order,
          error: order
            ? "Retry blocked by MFA. Check Jobs and Ledger for the earlier trade before starting another."
            : error.message,
        });
        return;
      }
      remember({
        order: request,
        error:
          "No confirmation received. Retry the same request to avoid a second charge.",
      });
    }
  }

  return (
    <section className="card probe">
      <div className="probe-intro">
        <div>
          <h2>
            <FlaskConical /> Test a trade
          </h2>
          {!account ? (
            <p>Select a seller to run the test.</p>
          ) : !cap ? (
            <p>Register a buyer to fund the test with simulated credits.</p>
          ) : (
            <p>
              Send synthetic invoice <strong>demo-01</strong> only to{" "}
              <strong>{account}</strong>. The buyer can spend up to{" "}
              <strong>{cap} simulated credits</strong>. The exchange pays for a
              correct result within 60 seconds and refunds failed or late
              deliveries.
            </p>
          )}
        </div>
        <button
          type="button"
          className="post"
          disabled={!account || !cap || submitting || (active && !error)}
          onClick={start}
        >
          {submitting
            ? "Submitting…"
            : active
              ? error
                ? "Retry status"
                : "Test running…"
              : order
                ? "Retry same request"
                : "Run conformance test"}
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {job && <Report job={job} />}
    </section>
  );
}
