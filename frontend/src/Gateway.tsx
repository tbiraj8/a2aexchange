import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { ArrowLeftRight } from "lucide-react";
import "@fontsource-variable/inter";
import "./style.css";
import "./gateway.css";
import Seller from "./Seller";
import Operations from "./Operations";
import ManagedLogin, { type Session } from "./ManagedLogin";

function Gateway() {
  const [auth, setAuth] = useState<{
    managed: boolean;
    session: Session | null;
  } | null>();
  useEffect(() => {
    fetch("/api/auth/session", { cache: "no-store" })
      .then(async (response) => {
        if (!response.ok) throw Error();
        setAuth(await response.json());
      })
      .catch(() => setAuth(null));
  }, []);
  if (auth === undefined)
    return (
      <main className="wrap">
        <p>Checking session…</p>
      </main>
    );
  if (!auth)
    return (
      <main className="wrap">
        <p role="alert">Unable to connect to the gateway.</p>
        <button onClick={() => location.reload()}>Retry</button>
      </main>
    );
  return auth.managed ? (
    <ManagedLogin initial={auth.session} />
  ) : (
    <LocalGateway />
  );
}

function LocalGateway() {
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
          <Operations
            owner={role === "Owner"}
            token={token}
            logout={() => connect("")}
          />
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
              <option>Owner</option>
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

createRoot(document.getElementById("root")!).render(<Gateway />);
