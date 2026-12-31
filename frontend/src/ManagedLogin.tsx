import { useEffect, useState } from "react";
import { ArrowLeftRight, ArrowRight, ShieldCheck } from "lucide-react";
import Operator from "./Operator";
import Operations from "./Operations";

export type Session = {
  role: "owner" | "buyer" | "operator";
  account: string;
  expires: number;
  token: string;
};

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

  if (session?.role === "operator")
    return <Operator session={session} logout={logout} authError={error} />;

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
          <p className="note">Sessions last up to five minutes.</p>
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
