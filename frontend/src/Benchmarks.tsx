import { useState } from "react";
import { ChartColumn, Download, Play, Search } from "lucide-react";
import replay from "./replay.json";
import { compare, strategies, type Strategy } from "./compare";
import "./benchmarks.css";

const seconds = (value: number | null) => (value === null ? "—" : value + "s");
const cost = (value: number | null) =>
  value === null ? "—" : value.toFixed(2) + "¢";

export default function Benchmarks() {
  const [report, setReport] = useState(() => compare(replay, 11, 30));
  const [focus, setFocus] = useState<Strategy>("best_value");
  const [error, setError] = useState("");
  const [provider, setProvider] = useState(0);
  const [issues, setIssues] = useState(true);
  const selected = report.rows[provider];
  const attempts = selected.attempts.filter(
    (a) => !issues || a.outcome !== "Correct",
  );
  const { rows, baseline, savingsPercent } = report;
  const best = rows.find((r) => r.name === baseline);
  const routed = rows[0];
  const maxCost = Math.max(1, ...rows.map((r) => r.costPerSuccessCents ?? 0));
  const maxTime = Math.max(1, ...rows.map((r) => r.p95 ?? 0));
  return (
    <div className="bench">
      <form
        className="card"
        onSubmit={(e) => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          try {
            setReport(
              compare(
                replay,
                Number(form.get("budget")),
                Number(form.get("deadline")),
                focus,
                focus === "custom"
                  ? {
                      quality: Number(form.get("quality")),
                      cost: Number(form.get("cost")),
                      speed: Number(form.get("speed")),
                    }
                  : report.weights.custom,
              ),
            );
            setProvider(0);
            setError("");
          } catch (err) {
            setError((err as Error).message);
          }
        }}
      >
        <div>
          <strong>Recorded replay</strong>
          <p>
            {replay.invoices.length} synthetic invoices ·{" "}
            {replay.providers.length} scripted providers
          </p>
        </div>
        <label>
          Budget per job
          <div className="num">
            <input
              name="budget"
              type="number"
              required
              min="1"
              max="2147483647"
              defaultValue="11"
            />{" "}
            cr
          </div>
        </label>
        <label>
          Deadline
          <div className="num">
            <input
              name="deadline"
              type="number"
              required
              min="1"
              max="2147483647"
              defaultValue="30"
            />{" "}
            sec
          </div>
        </label>
        <label>
          Focus strategy
          <select
            name="strategy"
            value={focus}
            onChange={(e) => {
              setFocus(e.target.value as Strategy);
              setError("");
            }}
          >
            {Object.entries(strategies).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        {focus === "custom" &&
          Object.entries(report.weights.custom).map(([key, v]) => (
            <label key={key}>
              {key[0].toUpperCase() + key.slice(1)} (%)
              <input
                className="num"
                type="number"
                name={key}
                min="0"
                max="100"
                required
                defaultValue={v}
              />
            </label>
          ))}
        <button className="post">
          <Play />
          Run comparison
        </button>
        {error && <p role="alert">{error}</p>}
      </form>
      <section className="card">
        <div className="bench-heading">
          <h2>
            <ChartColumn />
            {routed.name} · {report.budget} cr / {report.deadlineSeconds}s
          </h2>
          <a
            download={`synthetic-${report.strategy}-${report.budget}cr-${report.deadlineSeconds}s.json`}
            href={
              "data:application/json;charset=utf-8," +
              encodeURIComponent(JSON.stringify(report, null, 2))
            }
          >
            <Download />
            Export JSON
          </a>
        </div>
        <p role="status">
          {savingsPercent === null || !best ? (
            "No correct, on-time results for routing or its baseline. Try a higher budget or a longer deadline."
          ) : (
            <>
              Compared with {best.name}, the lowest-cost direct provider,
              routing costs{" "}
              {Math.abs(savingsPercent) < 0.05
                ? "the same"
                : Math.abs(savingsPercent).toFixed(1) +
                  "% " +
                  (savingsPercent > 0 ? "less" : "more")}{" "}
              per success. Correct and on time for {routed.correct}/
              {routed.submitted} invoices vs. {best.correct}/{best.submitted}.
            </>
          )}
        </p>
        {report.betterDirect.map((name) => {
          const direct = rows.find((row) => row.name === name)!;
          return (
            <p key={name}>
              <strong>{name} alone cost less per success</strong> with at least
              as many correct and timely deliveries. It returned{" "}
              {direct.correct}/{direct.submitted} correct results on time at{" "}
              {cost(direct.costPerSuccessCents)} each, compared with{" "}
              {cost(routed.costPerSuccessCents)} for routing.
            </p>
          );
        })}
        <p>
          {routed.competitive}/{routed.submitted} invoices had competing offers
          · {routed.matched - routed.competitive} single-source ·{" "}
          {routed.submitted - routed.matched} unmatched
        </p>
        <div className="bench-scroll">
          <table aria-label="Provider comparison">
            <thead>
              <tr>
                <th>Strategy</th>
                <th>Correct &amp; on time</th>
                <th>Matched</th>
                <th>Timeouts</th>
                <th>p50 / p95</th>
                <th>Cost / success</th>
                <th>Paid / refunded</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.name}>
                  <th scope="row">{r.name}</th>
                  <td>
                    <div className="bench-rate">
                      <progress
                        max={r.submitted}
                        value={r.correct}
                        aria-label={r.name + " correct and on time"}
                      />
                      {r.correct}/{r.submitted}
                    </div>
                  </td>
                  <td>
                    {r.matched}/{r.submitted}
                  </td>
                  <td>{r.timeouts}</td>
                  <td>
                    {seconds(r.p50)} / {seconds(r.p95)}
                    {r.p95 !== null && (
                      <progress
                        aria-label={r.name + " p95 seconds"}
                        max={maxTime}
                        value={r.p95}
                      />
                    )}
                  </td>
                  <td>
                    {cost(r.costPerSuccessCents)}
                    {r.costPerSuccessCents !== null && (
                      <progress
                        aria-label={r.name + " cents per success"}
                        max={maxCost}
                        value={r.costPerSuccessCents}
                      />
                    )}
                  </td>
                  <td>
                    {r.paid} / {r.refunded} cr
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p>
          All costs and times are simulated. Each attempt costs{" "}
          {replay.providers
            .map((p) => p.costCents + "¢ for " + p.name)
            .join(", ")}
          , including failures. Refunds return credits only. Balances stay
          unchanged.
        </p>
        <details>
          <summary>How the comparison works</summary>
          <p>
            Each strategy gets the same invoices and limits. Direct runs
            consider one seller. Each route learns only from its own prior
            outcomes. Best Value weights quality at 60%, cost at 30% and speed
            at 10%. Quality starts at 50% and uses (paid + 2) / (settled + 4).
            Cost and speed measure the unused fractions of the budget and
            deadline. Custom uses {report.weights.custom.quality}% quality,{" "}
            {report.weights.custom.cost}% cost and {report.weights.custom.speed}
            % speed. All routes filter on budget and ETA first. Each seller
            accepts one credit below its quote.
          </p>
          <p>
            Success requires exact vendor, invoice ID and total before the
            deadline. Cost per success divides all attempt costs by successes. A
            dash means no usable sample. Latency covers matched jobs, counting
            late and missing responses at the deadline. The baseline minimizes
            cost per success, even if it covers fewer invoices.
          </p>
          <p>
            This scripted replay cannot establish real provider performance or
            savings.
          </p>
        </details>
      </section>
      <section className="card">
        <div className="bench-heading">
          <h2>
            <Search />
            Invoice details
          </h2>
          <label>
            <input
              type="checkbox"
              checked={issues}
              onChange={(e) => setIssues(e.target.checked)}
            />{" "}
            Only failures and unmatched
          </label>
          <select
            aria-label="Inspect strategy"
            value={provider}
            onChange={(e) => setProvider(Number(e.target.value))}
          >
            {rows.map((r, i) => (
              <option key={r.name} value={i}>
                {r.name}
              </option>
            ))}
          </select>
        </div>
        {attempts.length === 0 ? (
          <p>All invoices were correct and on time.</p>
        ) : (
          <div className="bench-scroll">
            <table aria-label="Invoice results">
              <thead>
                <tr>
                  <th>Invoice</th>
                  <th>Provider</th>
                  <th>Outcome</th>
                  <th>Time</th>
                  <th>Attempt cost</th>
                  <th>Settlement</th>
                </tr>
              </thead>
              <tbody>
                {attempts.map((a) => (
                  <tr key={a.invoice}>
                    <th scope="row">{a.invoice}</th>
                    <td>{a.provider ?? "—"}</td>
                    <td>
                      {a.outcome}
                      {a.fields.length ? " · " + a.fields.join(", ") : ""}
                    </td>
                    <td>{seconds(a.seconds)}</td>
                    <td>{a.costCents}¢</td>
                    <td>
                      {a.paid
                        ? a.paid + " cr paid"
                        : a.refunded
                          ? a.refunded + " cr refunded"
                          : "No transfer"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
