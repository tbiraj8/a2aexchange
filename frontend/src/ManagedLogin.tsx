import SessionWarning from "./SessionWarning";
import Brand from "./Brand";
import { useEffect, useState } from "react";
import { ArrowRight, ShieldCheck } from "lucide-react";
import Operator from "./Operator";
import Operations from "./Operations";

export type Session = {
  role: "owner" | "buyer" | "operator";
  account: string;
  expires: number;
  reauth_required: boolean;
  token: string;
};

export default function ManagedLogin({ initial }: { initial: Session | null }) {
  const [session, setSession] = useState(initial);
  const [error, setError] = useState(
    new URLSearchParams(location.search).has("signin")
      ? "Sign-in failed. Check your invitation or contact the workspace owner."
      : "",
  );

  const token = session?.token;
  const admin = session?.role === "operator" || session?.role === "owner";
  function expire() {
    setSession(null);
    setError("Your session ended. Sign in again to continue.");
  }

  useEffect(() => {
    if (!session) return;
    const timer = window.setTimeout(
      expire,
      Math.max(0, session.expires * 1000 - Date.now()),
    );
    return () => window.clearTimeout(timer);
  }, [session]);

  useEffect(() => {
    if (!token) return;
    let active = true;
    let issued = 0,
      applied = 0;
    let lastRenewal = 0;
    async function check(renew = false) {
      const sequence = ++issued;
      try {
        const response = await fetch("/api/auth/session", {
          cache: "no-store",
          method: renew ? "POST" : "GET",
          headers: renew ? { Authorization: "Bearer " + token } : {},
        });
        if (!active || sequence < applied) return;
        if (response.status === 401 || response.status === 403) return expire();
        if (!response.ok) return;
        const next: Session | null = (await response.json()).session;
        if (!active || sequence < applied) return;
        applied = sequence;
        if (!next || next.token !== token) return expire();
        // A slower poll may have started before an activity update.
        setSession((current) =>
          current?.token === token &&
          (next.expires !== current.expires ||
            next.reauth_required !== current.reauth_required)
            ? next
            : current,
        );
      } catch {
        // Keep the local expiry timer running during a network interruption.
      }
    }
    function activity(event: Event) {
      if (
        !event.isTrusted ||
        document.hidden ||
        Date.now() - lastRenewal < 15000
      )
        return;
      lastRenewal = Date.now();
      void check(true);
    }
    const events = ["pointerdown", "keydown", "wheel", "touchmove"];
    const poll = () => void check();
    const interval = window.setInterval(poll, 15000);
    window.addEventListener("pageshow", poll);
    if (admin)
      for (const name of events)
        window.addEventListener(name, activity, { passive: true });
    return () => {
      active = false;
      window.clearInterval(interval);
      window.removeEventListener("pageshow", poll);
      for (const name of events) window.removeEventListener(name, activity);
    };
  }, [token, admin]);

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

  if (session?.role === "operator")
    return <Operator session={session} logout={logout} authError={error} />;

  return (
    <main className="wrap gateway">
      <div className="bar">
        <Brand />
        {session ? (
          <button onClick={logout}>Sign out</button>
        ) : (
          <span>Private workspace</span>
        )}
      </div>
      {session ? (
        <>
          {error && <p role="alert">{error}</p>}
          <SessionWarning
            expires={session.expires}
            reauthRequired={session.reauth_required}
          />
          <Operations
            owner={session.role === "owner"}
            token={session.token}
            logout={logout}
          />
        </>
      ) : (
        <section className="card access managed-login">
          <ShieldCheck aria-hidden="true" />
          <h1>Sign in to your workspace</h1>
          <p>
            Enter the username from your invitation on the next screen. Have
            your authenticator app ready.
          </p>
          {error && <p role="alert">{error}</p>}
          <button
            className="post"
            onClick={() => location.assign("/api/auth/login")}
          >
            Sign in with Cognito <ArrowRight />
          </button>
          <p className="note">
            Admin sessions last up to eight hours and end after 30 minutes of
            inactivity. Changes require a fresh MFA sign-in. Buyer sessions last
            up to five minutes.
          </p>
          <details>
            <summary>Need help signing in?</summary>
            <p>
              Each role has a separate username and password. Use the invitation
              for the role you want to open.
            </p>
            <p>
              On your first visit, use the temporary password, set a new
              password and connect your authenticator app. On another browser,
              use the new password and a fresh code.
            </p>
            <p>
              If you forgot your password, select{" "}
              <strong>Forgot your password?</strong> on the Cognito sign-in
              screen. For an expired invitation or a lost authenticator, contact
              your workspace administrator.
            </p>
          </details>
        </section>
      )}
    </main>
  );
}
