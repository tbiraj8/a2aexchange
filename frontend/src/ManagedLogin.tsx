import { useEffect, useState } from "react";
import { ArrowLeftRight, ArrowRight, ShieldCheck } from "lucide-react";
import Operations from "./Operations";

export type Session = {
  role: "owner" | "buyer" | "operator";
  account: string;
  expires: number;
  token: string;
};

type Overview = {
  controls: { awards_paused: boolean; paused_reason: string | null };
  reconciled: boolean;
  workspaces: {
    workspace: string;
    held: number;
    active_jobs: number;
    overdue_jobs: number;
  }[];
};

function Operator({ token }: { token: string }) {
  const [data, setData] = useState<Overview>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("");

  async function refresh() {
    const response = await fetch("/api/operator/overview", {
      headers: { Authorization: "Bearer " + token },
      cache: "no-store",
    });
    if (!response.ok) throw Error();
    setData(await response.json());
  }

  useEffect(() => {
    refresh().catch(() =>
      setError("Unable to load the operator overview. Sign in again."),
    );
  }, [token]);

  async function changeAwards() {
    if (!data || !reason.trim()) return;
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/operator/awards", {
        method: "PUT",
        headers: {
          Authorization: "Bearer " + token,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          paused: !data.controls.awards_paused,
          reason: reason.trim(),
        }),
      });
      if (!response.ok) throw Error();
      setReason("");
      await refresh();
    } catch {
      setError("Could not confirm the award setting. Reload before retrying.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card access">
      <h1>Platform operations</h1>
      {error && <p role="alert">{error}</p>}
      {data && (
        <>
          <p>
            {data.reconciled
              ? "All ledgers reconciled"
              : "Ledger discrepancy detected"}
          </p>
          {data.workspaces.map((w) => (
            <div key={w.workspace}>
              <strong>{w.workspace}</strong>
              <p>
                {w.active_jobs} active jobs · {w.overdue_jobs} overdue ·{" "}
                {w.held} credits held
              </p>
            </div>
          ))}
          <h2>
            {data.controls.awards_paused ? "Awards paused" : "Awards active"}
          </h2>
          <p>{data.controls.paused_reason}</p>
          <p>
            This setting affects all workspaces. Refunds continue while awards
            are paused.
          </p>
          <label>
            Reason for changing awards
            <input
              value={reason}
              maxLength={200}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <button
            className="post"
            disabled={busy || !!error || !reason.trim()}
            onClick={changeAwards}
          >
            {data.controls.awards_paused
              ? "Resume new awards"
              : "Pause new awards"}
          </button>
        </>
      )}
    </section>
  );
}

export default function ManagedLogin({ initial }: { initial: Session | null }) {
  const [session, setSession] = useState(initial);
  const [error, setError] = useState(
    new URLSearchParams(location.search).has("signin")
      ? "Sign-in failed. Check your invitation or contact the workspace owner."
      : "",
  );

  useEffect(() => {
    if (!session) return;
    const expire = () => {
      setSession(null);
      setError("Your session ended. Sign in again to continue.");
    };
    const timer = window.setTimeout(
      expire,
      Math.max(0, session.expires * 1000 - Date.now()),
    );
    const check = async () => {
      try {
        const response = await fetch("/api/auth/session", {
          cache: "no-store",
        });
        if (
          response.ok &&
          (await response.json()).session?.token !== session.token
        )
          expire();
      } catch {
        // Keep the local expiry timer running during a network interruption.
      }
    };
    const interval = window.setInterval(check, 15000);
    window.addEventListener("pageshow", check);
    return () => {
      window.clearTimeout(timer);
      window.clearInterval(interval);
      window.removeEventListener("pageshow", check);
    };
  }, [session]);

  async function logout() {
    try {
      const response = await fetch("/api/auth/logout", { method: "POST" });
      if (!response.ok) throw Error();
      setSession(null);
      location.replace((await response.json()).location);
    } catch {
      setError("Sign-out could not be confirmed. Please try again.");
    }
  }

  return (
    <main className="wrap gateway">
      <div className="bar">
        <div className="brand">
          <i>
            <ArrowLeftRight />
          </i>
          A2A Exchange
        </div>
        {session ? (
          <button onClick={logout}>Sign out</button>
        ) : (
          <span>Private workspace</span>
        )}
      </div>
      {session ? (
        <>
          {error && <p role="alert">{error}</p>}
          {session.role === "operator" ? (
            <Operator token={session.token} />
          ) : (
            <Operations
              owner={session.role === "owner"}
              token={session.token}
              logout={logout}
            />
          )}
        </>
      ) : (
        <section className="card access managed-login">
          <ShieldCheck aria-hidden="true" />
          <h1>Sign in to your workspace</h1>
          <p>
            Use the username from your invitation and your authenticator app.
          </p>
          {error && <p role="alert">{error}</p>}
          <button
            className="post"
            onClick={() => location.assign("/api/auth/login")}
          >
            Sign in with Cognito <ArrowRight />
          </button>
          <p className="note">Sessions last up to five minutes.</p>
        </section>
      )}
    </main>
  );
}
