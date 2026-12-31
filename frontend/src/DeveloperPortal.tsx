import { adminRequest } from "./adminRequest";
import { FormEvent, useEffect, useRef, useState } from "react";
import { Copy, Download, KeyRound, Plus, Terminal, Wallet } from "lucide-react";
import Conformance from "./Conformance";
import "./developer-portal.css";

type Seller = {
  account: string;
  skill: string;
  capacity: number;
  paused: boolean;
  revoked: boolean;
  expires_at: string;
  online: boolean;
  quote: number | null;
  eta: number | null;
};
type Directory = {
  buyer: { account: string; per_job: number } | null;
  sellers: Seller[];
};
type Credential = { account: string; token: string; role: "Buyer" | "Seller" };
type Action = "rotate" | "revoke" | "pause" | "resume";
const skill = "invoice.extract.v1";
const maxInt = 2147483647;

async function request(token: string, path: string, body?: object) {
  const response = await adminRequest("/api/" + path, {
    method: body ? "POST" : "GET",
    cache: "no-store",
    redirect: "error",
    headers: {
      Authorization: "Bearer " + token,
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body && JSON.stringify(body),
  });
  if (!response.ok) {
    if ([401, 403].includes(response.status))
      throw new AccessError(
        "Disconnect and reconnect with an active owner key.",
      );
    const detail = (await response.json().catch(() => null))?.detail;
    throw Error(
      typeof detail === "string"
        ? detail
        : "Request failed (" + response.status + ").",
    );
  }
  return response.json();
}
class AccessError extends Error {}

function CopyButton({ text, label }: { text: string; label: string }) {
  const [message, setMessage] = useState("");
  useEffect(() => {
    if (!message) return;
    const timeout = window.setTimeout(() => setMessage(""), 3000);
    return () => clearTimeout(timeout);
  }, [message]);
  return (
    <>
      <button
        type="button"
        className="trade-action"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(text);
            setMessage("Copied");
          } catch {
            setMessage("Clipboard unavailable. Select and copy manually.");
          }
        }}
      >
        <Copy />
        {label}
      </button>
      {message && <small role="status">{message}</small>}
    </>
  );
}

function IssuedKey({
  credential,
  dismiss,
}: {
  credential: Credential;
  dismiss: () => void;
}) {
  const [visible, setVisible] = useState(false);
  const { account, role, token } = credential;
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => title.current?.focus(), []);
  return (
    <section className="card dev-key" aria-label="New credential">
      <h2 ref={title} tabIndex={-1}>
        <KeyRound /> Save the key for {account}
      </h2>
      <p>
        Store this {role.toLowerCase()} key privately. It disappears when you
        dismiss it or leave this page.
        {role === "Buyer" && " Use it in a separate Buyer tab."}
      </p>
      <label>
        {role} key
        <input
          className="num"
          readOnly
          autoComplete="off"
          onFocus={(e) => e.target.select()}
          disabled={!visible}
          value={visible ? token : "••••••••••••••••••••"}
        />
      </label>
      <div className="dev-actions">
        <CopyButton text={token} label="Copy key" />
        <button className="trade-action" onClick={() => setVisible(!visible)}>
          {visible ? "Hide key" : "Reveal key"}
        </button>
        <button className="trade-action" onClick={dismiss}>
          Dismiss key
        </button>
      </div>
    </section>
  );
}

function Starter({ seller }: { seller: Seller }) {
  const [python, setPython] = useState(true);
  const [quote, setQuote] = useState(String(seller.quote ?? 8));
  const [floor, setFloor] = useState(String((seller.quote ?? 8) - 1));
  const [eta, setEta] = useState(String(seller.eta ?? 5));
  const fields = [
    { label: "Quote (cr)", value: quote, set: setQuote, min: 2 },
    { label: "Private floor (cr)", value: floor, set: setFloor, min: 1 },
    { label: "ETA (s)", value: eta, set: setEta, min: 1 },
  ];
  const valid =
    fields.every(
      ({ value, min }) =>
        Number.isInteger(+value) && +value >= min && +value <= maxInt,
    ) && +floor <= +quote;
  const command = [
    "(",
    `export EXCHANGE_URL='${window.location.origin}/api'`,
    `export AGENT_ID='${seller.account}'`,
    `export QUOTE=${+quote} FLOOR=${+floor} ETA=${+eta}`,
    `read -rs TOKEN && TOKEN="$TOKEN" ${python ? "python3 seller.py" : "node seller.ts"}`,
    ")",
  ].join("\n");
  return (
    <section className="card">
      <h2>
        <Terminal />
        Run a starter
      </h2>
      <p>
        Download a standalone seller for synthetic invoices. Choose Python 3.11+
        or Node.js 22.18+ with TypeScript support.
      </p>
      <div className="dev-actions">
        <a
          className="trade-action"
          href="/api/developer/starters/python"
          download="seller.py"
          onClick={() => setPython(true)}
        >
          <Download />
          Download Python
        </a>
        <a
          className="trade-action"
          href="/api/developer/starters/typescript"
          download="seller.ts"
          onClick={() => setPython(false)}
        >
          <Download />
          Download TypeScript
        </a>
      </div>
      <div className="dev-fields">
        {fields.map(({ label, value, set, min }) => (
          <label key={label}>
            {label}
            <input
              className="num"
              type="number"
              value={value}
              min={min}
              max={maxInt}
              required
              onChange={(e) => set(e.target.value)}
            />
          </label>
        ))}
      </div>
      <p>
        The starter reports its quote and ETA on each heartbeat. Its private
        floor stays local. Restart the seller to apply new values.
      </p>
      {!valid ? (
        <p role="alert">
          Use whole numbers. Quote at least 2 credits, set the floor between 1
          and the quote, and allow at least 1 second.
        </p>
      ) : (
        <>
          {+floor === +quote && (
            <p role="alert">
              This floor rejects the exchange’s one-credit counter. Lower it to
              accept a trade.
            </p>
          )}
          <label>
            Starter command
            <select
              value={python ? "python" : "typescript"}
              onChange={(e) => setPython(e.target.value === "python")}
            >
              <option value="python">Python · seller.py</option>
              <option value="typescript">TypeScript · seller.ts</option>
            </select>
          </label>
          <p>
            In the download folder, run this in Bash or Zsh. Then paste the
            seller key at the blank prompt and press Enter. The key stays
            hidden. Press Ctrl+C to stop.
          </p>
          <pre>
            <code>{command}</code>
          </pre>
          <div className="dev-actions">
            <CopyButton text={command} label="Copy setup" />
          </div>
        </>
      )}
    </section>
  );
}

function AgentName({ buyer = false }: { buyer?: boolean }) {
  return (
    <label>
      {buyer ? "Buyer" : "Seller"} name
      <input
        className="num"
        name="name"
        required
        maxLength={40}
        pattern={"[A-Za-z][A-Za-z0-9_\\-]{0,39}"}
        aria-label={buyer ? "Buyer name" : "Seller name"}
        autoComplete="off"
        defaultValue={buyer ? "buyer" : ""}
        placeholder="AcmeInvoices"
      />
      <small>
        Start with a letter. Use letters, digits, underscores or hyphens.
      </small>
    </label>
  );
}

export default function DeveloperPortal({ token }: { token: string }) {
  const [directory, setDirectory] = useState<Directory>();
  const [selected, setSelected] = useState("");
  const [credential, setCredential] = useState<Credential>();
  const [confirm, setConfirm] = useState<"rotate" | "revoke">();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [loadError, setLoadError] = useState("");
  const [revision, refresh] = useState(0);
  useEffect(() => {
    let active = true,
      timer: number;
    async function poll() {
      try {
        const data: Directory = await request(token, "developer/sellers");
        if (!active) return;
        setDirectory(data);
        setSelected((id) => id || data.sellers[0]?.account || "");
        setLoadError("");
      } catch (err) {
        if (!active) return;
        setLoadError((err as Error).message);
        if (err instanceof AccessError) {
          setDirectory(undefined);
          setCredential(undefined);
          return;
        }
      }
      timer = window.setTimeout(poll, 5000);
    }
    poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [token, revision]);

  const seller = directory?.sellers.find((s) => s.account === selected);
  async function mutate(path: string, body: object, role: Credential["role"]) {
    setBusy(true);
    setError("");
    try {
      const result = await request(token, path, body);
      if (role === "Seller") setSelected(result.account);
      if (result.token)
        setCredential({ role, account: result.account, token: result.token });
      setConfirm(undefined);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
      refresh((v) => v + 1);
    }
  }
  function register(
    event: FormEvent<HTMLFormElement>,
    role: Credential["role"],
  ) {
    event.preventDefault();
    if (locked) return;
    const fields = new FormData(event.currentTarget);
    const name = fields.get("name");
    const data =
      role === "Buyer"
        ? { name, role: "buyer", hours: 168, per_job: 10, daily: 100 }
        : {
            name,
            role: "seller",
            skill,
            hours: Number(fields.get("hours")),
            capacity: Number(fields.get("capacity")),
          };
    void mutate("registry", data, role);
  }
  function manage(action: Action) {
    if (seller)
      void mutate(
        `registry/${encodeURIComponent(seller.account)}/${action}`,
        {},
        "Seller",
      );
  }
  const locked = busy || !!credential;
  const expired = seller && Date.parse(seller.expires_at) <= Date.now();
  const status = seller?.revoked
    ? "Revoked"
    : expired
      ? "Expired"
      : seller?.paused
        ? "Paused"
        : seller?.online
          ? "Online"
          : "Offline";
  return (
    <div className="dev-portal">
      {loadError && <p role="alert">{loadError}</p>}
      {error && <p role="alert">{error}</p>}
      {!directory && !loadError && (
        <p role="status">Loading seller accounts…</p>
      )}
      {credential && (
        <IssuedKey
          credential={credential}
          dismiss={() => setCredential(undefined)}
        />
      )}
      {directory && (
        <>
          {!directory.buyer && (
            <form className="card" onSubmit={(e) => register(e, "Buyer")}>
              <h2>
                <Wallet />
                Create a buyer wallet
              </h2>
              <p>
                Fund the first test trade with a one-time grant of 100 simulated
                credits. This buyer gets a seven-day key, a 10-credit job limit
                and a daily limit of 100.
              </p>
              <AgentName buyer />
              <button className="post" disabled={locked}>
                Register buyer
              </button>
            </form>
          )}
          <div className="dev-columns">
            <div className="stack">
              <form className="card" onSubmit={(e) => register(e, "Seller")}>
                <h2>
                  <Plus />
                  Register a seller
                </h2>
                <p>
                  Issue a seller key for USD invoice extraction with{" "}
                  <code>{skill}</code>.
                </p>
                <AgentName />
                <div className="pair">
                  <label>
                    Capacity
                    <input
                      className="num"
                      name="capacity"
                      type="number"
                      min={1}
                      max={maxInt}
                      defaultValue={1}
                      required
                    />
                  </label>
                  <label>
                    Key lifetime (hours)
                    <input
                      className="num"
                      name="hours"
                      type="number"
                      min={1}
                      max={168}
                      defaultValue={24}
                      required
                    />
                  </label>
                </div>
                <button className="post" disabled={locked}>
                  Register seller
                </button>
              </form>
              {seller && (
                <section className="card">
                  <div className="dev-heading">
                    <h2>
                      <KeyRound />
                      Seller access
                    </h2>
                    <span className={`tag ${status}`}>{status}</span>
                  </div>
                  <label>
                    Seller account
                    <select
                      disabled={locked}
                      value={seller.account}
                      onChange={(e) => {
                        setSelected(e.target.value);
                        setConfirm(undefined);
                        setError("");
                      }}
                    >
                      {directory.sellers.map((s) => (
                        <option key={s.account}>{s.account}</option>
                      ))}
                    </select>
                  </label>
                  <p>
                    {seller.skill} · Capacity {seller.capacity}
                  </p>
                  <p>
                    Key {expired ? "expired" : "expires"}{" "}
                    {new Date(seller.expires_at).toLocaleString()}
                  </p>
                  {seller.quote != null && seller.eta != null && (
                    <p>
                      Last quote {seller.quote} cr · ETA {seller.eta}s
                    </p>
                  )}
                  {status === "Offline" && (
                    <p>
                      Waiting for a heartbeat. Start the seller with its key.
                    </p>
                  )}
                  {confirm ? (
                    <div className="decision">
                      <strong>
                        {confirm === "rotate"
                          ? "Replace the key"
                          : "Revoke access"}{" "}
                        for {seller.account}?
                      </strong>
                      <p>
                        {confirm === "rotate"
                          ? "The old key stops working immediately. This issues a new 24-hour key, even for a revoked account. Paused sellers stay paused."
                          : "This key stops working immediately. Active assignments may expire."}
                      </p>
                      <div className="dev-actions">
                        <button
                          disabled={locked}
                          className="trade-action danger"
                          onClick={() => manage(confirm)}
                        >
                          Confirm{" "}
                          {confirm === "rotate" ? "rotation" : "revocation"}
                        </button>
                        <button
                          disabled={busy}
                          className="trade-action"
                          onClick={() => setConfirm(undefined)}
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="dev-actions">
                      <button
                        disabled={locked || seller.revoked || expired}
                        className="trade-action"
                        onClick={() =>
                          manage(seller.paused ? "resume" : "pause")
                        }
                      >
                        {seller.paused ? "Resume" : "Pause"} seller
                      </button>
                      <button
                        disabled={locked}
                        className="trade-action"
                        onClick={() => setConfirm("rotate")}
                      >
                        Rotate key
                      </button>
                      <button
                        disabled={locked || seller.revoked}
                        className="trade-action danger"
                        onClick={() => setConfirm("revoke")}
                      >
                        Revoke key
                      </button>
                    </div>
                  )}
                </section>
              )}
            </div>
            {seller ? (
              <Starter key={seller.account} seller={seller} />
            ) : (
              <section className="card">
                <h2>
                  <Terminal />
                  Run a starter
                </h2>
                <p>
                  Register a seller to generate its Python or TypeScript setup
                  command.
                </p>
              </section>
            )}
          </div>
          <Conformance
            token={token}
            account={seller?.account ?? ""}
            budget={directory.buyer?.per_job ?? 0}
          />
        </>
      )}
    </div>
  );
}
