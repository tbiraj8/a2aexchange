import { useState } from "react";
import { createRoot } from "react-dom/client";
import { ArrowLeftRight } from "lucide-react";
import "@fontsource-variable/inter";
import "./style.css";
import "./gateway.css";
import Seller from "./Seller";
import Operations from "./Operations";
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
