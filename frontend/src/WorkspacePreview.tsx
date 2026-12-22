import { useState } from "react";
import { simulate } from "./browser-demo";
import Buyer from "./Buyer";
import { SellerView } from "./Seller";
import type { Job, Snapshot } from "./main";

function deadline(job: Job) {
  return new Date(
    Date.parse(job.created_at) + job.deadline_seconds * 1000,
  ).toISOString();
}
function transfers(snapshot: Snapshot, j: Job) {
  return snapshot.ledger
    .filter((t) => t.job_id === j.id)
    .map((t) => t.id)
    .reverse();
}
function preview(path: string, body?: object) {
  const s = simulate("snapshot") as Snapshot;
  if (path === "workspace")
    return {
      account: "Demo buyer",
      credits: s.accounts[0].credits,
      held: s.jobs.reduce((n, j) => n + j.reserved, 0),
      spent: 100 - s.accounts[0].credits,
      per_job: 100,
      daily: 100,
      paused: false,
      invoices: Object.keys(documents),
      jobs: s.jobs,
      sellers: s.sellers.map((p) => ({ ...p, id: p.name })),
    };
  if (path === "message:send") {
    const { message } = body as {
      message: { messageId: string; parts: { data: object }[] };
    };
    return {
      task: simulate(
        "jobs",
        {
          ...message.parts[0].data,
          scenario: "correct",
          request_id: message.messageId,
        },
        4000,
      ),
    };
  }
  const [, id, action] = path.split("/");
  if (action === "cancel") return simulate("cancel", { id });
  const job = s.jobs.find((j) => j.id === id);
  if (!job) throw Error("Unknown job");
  const seller = s.sellers.find((p) => p.id === job.seller)?.name;
  if (action === "receipt")
    return {
      ...job,
      seller: seller ?? null,
      price: job.price || null,
      reason: job.reason || null,
      transfers: transfers(s, job),
    };
  return {
    metadata: {
      deadline: deadline(job),
      offers: job.bids.map((b) => ({
        ...b,
        id: b.name,
        reason: b.reason?.split(" · floor")[0],
      })),
    },
    artifacts:
      job.state === "PAID"
        ? [
            {
              parts: [
                {
                  data: Object.fromEntries(
                    job.delivery.map((c) => [c.field, c.actual]),
                  ),
                },
              ],
            },
          ]
        : [],
  };
}
declare const __DEMO_DOCS__: Record<string, string> | null;
const documents = __DEMO_DOCS__ ?? {};
export default function WorkspacePreview({
  snapshot: s,
  onExit,
}: {
  snapshot: Snapshot;
  onExit: () => void;
}) {
  const [role, setRole] = useState("buyer");
  const seller = s.sellers.find((p) => p.id === role);
  return (
    <div className="gateway">
      <div className="preview-bar">
        <div>
          <strong>Workspace preview</strong>
          <p>Simulated agents and credits in this tab. Reload to reset.</p>
        </div>
        <label>
          View as
          <select value={role} onChange={(e) => setRole(e.target.value)}>
            <option value="buyer">Buyer</option>
            {s.sellers.map((p) => (
              <option key={p.id} value={p.id}>
                Seller · {p.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      {seller ? (
        <SellerView
          preview
          summary={{
            account: seller.name,
            credits: s.accounts.find((a) => a.id === seller.id)?.credits ?? 0,
            paused: false,
            capacity: 1,
            prompts: s.jobs
              .filter((j) => j.state === "OPEN")
              .map((j) => ({
                job_id: j.id,
                kind: "Quote request",
                expires_at: j.next_action,
              })),
            jobs: s.jobs
              .filter((j) => j.seller === seller.id)
              .map((j) => ({
                id: j.id,
                price: j.price,
                state: j.state,
                deadline_at: deadline(j),
                reason: j.reason,
                failed_fields: j.delivery
                  .filter((c) => !c.ok)
                  .map((c) => c.field),
                transfers: transfers(s, j),
              })),
          }}
        />
      ) : (
        <Buyer preview={preview} logout={onExit} />
      )}
    </div>
  );
}
