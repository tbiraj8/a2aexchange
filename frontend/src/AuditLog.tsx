import { useEffect, useRef, useState } from "react";
import { ShieldAlert } from "lucide-react";
import { appendAudit, refreshAudit, type AuditPage } from "./audit";
import { AuthError, request } from "./operationsRequest";

export default function AuditLog({
  token,
  logout,
}: {
  token: string;
  logout: () => void;
}) {
  const [audit, setAudit] = useState<AuditPage>({
    events: [],
    next_before_id: null,
  });
  const [older, setOlder] = useState<number | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [olderError, setOlderError] = useState("");
  const expanded = useRef(false);
  const latest = useRef(audit);
  const signOut = useRef(logout);
  signOut.current = logout;

  // A manual page request supersedes the poll. Only a complete refresh can
  // replace the last good page, even when several requests are needed.
  useEffect(() => {
    let active = true;
    let timer: number;
    async function fetchPage(before?: number): Promise<AuditPage> {
      if (!active) throw new Error("Audit view closed");
      const cursor = before == null ? "" : "&before_id=" + before;
      return request(token, "operations/audit?limit=50" + cursor);
    }
    async function load() {
      if (older === null && document.hidden) {
        timer = window.setTimeout(load, 2000);
        return;
      }
      try {
        const current = latest.current;
        let next: AuditPage;
        if (older !== null) next = appendAudit(current, await fetchPage(older));
        else if (expanded.current)
          next = await refreshAudit(current, fetchPage);
        else next = await fetchPage();
        if (!active) return;
        if (older !== null) expanded.current = true;
        if (older !== null || next.next_before_id === null) setOlderError("");
        latest.current = next;
        setAudit(next);
        setError("");
      } catch (e) {
        if (!active) return;
        if (e instanceof AuthError) return signOut.current();
        (older === null ? setError : setOlderError)((e as Error).message);
      }
      setBusy(false);
      if (older !== null) setOlder(null);
      else timer = window.setTimeout(load, 2000);
    }
    if (older !== null) setBusy(true);
    void load();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [token, older]);

  return (
    <section className="card">
      <h2>
        <ShieldAlert /> Redacted audit log
      </h2>
      <p>
        Append-only workspace changes. Tokens, invoice text and free-text review
        notes are excluded.
      </p>
      {error && <p role="alert">{error}</p>}
      {audit.events.map((ev) => (
        <div className="line" key={ev.id}>
          <strong>{ev.action}</strong>
          <span>
            {ev.actor.split(":").pop()}
            {ev.target ? " → " + ev.target.split(":").pop() : ""}
          </span>
          <span>{ev.reason ?? "—"}</span>
          <small>
            {new Date(ev.at).toISOString().slice(5, 23).replace("T", " ")} UTC
            {ev.correlation_id ? " · " + ev.correlation_id.slice(0, 8) : ""}
          </small>
        </div>
      ))}
      {!audit.events.length && !busy && !error && (
        <p className="quiet">No audit events recorded yet.</p>
      )}
      {olderError && <p role="alert">{olderError}</p>}
      {audit.next_before_id !== null && (
        <button
          type="button"
          className="trade-action"
          disabled={busy}
          onClick={() => setOlder(audit.next_before_id)}
        >
          Load older events
        </button>
      )}
    </section>
  );
}
