import { useEffect, useState } from "react";
import { History, Radio } from "lucide-react";

export type Summary = {
  account: string;
  credits: number;
  paused: boolean;
  capacity: number;
  prompts: { job_id: string; kind: string; expires_at: string }[];
  jobs: {
    id: string;
    price: number;
    state: string;
    reason: string;
    deadline_at: string;
    review_until?: string;
    failed_fields: string[];
    transfers: number[];
  }[];
};

export function Remaining({ deadline }: { deadline: string }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return (
    <time dateTime={deadline}>
      {Math.max(0, Math.ceil((Date.parse(deadline) - now) / 1000))}s remaining
    </time>
  );
}

class AuthError extends Error {}

export default function Seller({ token }: { token: string }) {
  const [summary, setSummary] = useState<Summary>();
  const [message, setMessage] = useState("Connecting…");
  useEffect(() => {
    let active = true;
    let timer: number;
    async function refresh() {
      let stop = false;
      try {
        const response = await fetch("/api/seller/workspace", {
          cache: "no-store",
          headers: { Authorization: "Bearer " + token },
        });
        if (!response.ok) {
          if ([401, 403].includes(response.status))
            throw new AuthError(
              "Seller access denied. Disconnect and use an active seller key.",
            );
          throw Error("Unable to load seller activity.");
        }
        const data = await response.json();
        if (active) {
          setSummary(data);
          setMessage("");
        }
      } catch (error) {
        if (active) {
          setMessage((error as Error).message);
          if (error instanceof AuthError) {
            stop = true;
            setSummary(undefined);
          }
        }
      }
      if (active && !stop) timer = window.setTimeout(refresh, 1500);
    }
    refresh();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [token]);
  if (!summary) return <p role="status">{message}</p>;
  return (
    <>
      {message && <p role="alert">{message}</p>}
      <SellerView summary={summary} />
    </>
  );
}
export function SellerView({
  summary,
  preview = false,
}: {
  summary: Summary;
  preview?: boolean;
}) {
  return (
    <>
      <div className="title">
        <div>
          <h1>Seller workspace</h1>
          <p>
            {summary.account} ·{" "}
            {summary.paused
              ? "New awards paused"
              : "Capacity " + summary.capacity}{" "}
            · Simulated credits
          </p>
        </div>
        <div className="cash">
          Earnings <strong>{summary.credits} cr</strong>
        </div>
      </div>
      <div className="grid">
        <section className="card">
          <h2>
            <Radio />
            Pending messages
          </h2>
          {!summary.prompts.length && <p>No pending messages.</p>}
          {summary.prompts.map((p) => (
            <div className="item" key={p.job_id + p.kind}>
              <strong>{p.kind}</strong>
              <span>{p.job_id.slice(0, 8)}</span>
              <Remaining deadline={p.expires_at} />
            </div>
          ))}
        </section>
        <section className="card">
          <h2>
            <History />
            Assignments and receipts
          </h2>
          {!summary.jobs.length && (
            <p>
              {preview
                ? "Post a job from the buyer view to see assignments here."
                : "No assignments yet. Run your seller client to receive work."}
            </p>
          )}
          {summary.jobs.map((j) => (
            <div className="receipt-row" key={j.id}>
              <div className="item">
                <strong>{j.state}</strong>
                <span>{j.price} cr</span>
                {j.state === "RESERVED" && (
                  <Remaining deadline={j.review_until ?? j.deadline_at} />
                )}
              </div>
              <p>
                {j.reason ?? "Awaiting delivery"}
                {j.failed_fields.length
                  ? " · " + j.failed_fields.join(", ")
                  : ""}
              </p>
              <p>Job {j.id}</p>
              <p>Transfer IDs {j.transfers.join(", ")}</p>
            </div>
          ))}
        </section>
      </div>
    </>
  );
}
