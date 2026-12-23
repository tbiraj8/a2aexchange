type Sample = { eta: number; elapsed: number | null; failures: string[] };
type Provider = {
  id: string;
  name: string;
  quote: number;
  costCents: number;
  cases: Record<string, Sample | null>;
};
type Replay = { version: string; invoices: string[]; providers: Provider[] };
type Outcome =
  | "Correct"
  | "Late"
  | "No response"
  | "Mismatch"
  | "No offer"
  | "Over budget"
  | "ETA too long"
  | "No match";
type Attempt = {
  invoice: string;
  provider: string | null;
  eligibleOffers: number;
  quoteSpread: number | null;
  outcome: Outcome;
  seconds: number | null;
  costCents: number;
  paid: number;
  refunded: number;
  fields: string[];
};

function attempt(
  invoice: string,
  providers: Provider[],
  budget: number,
  deadline: number,
): Attempt {
  const empty: Attempt = {
    invoice,
    provider: null,
    eligibleOffers: 0,
    quoteSpread: null,
    outcome: "No match",
    seconds: null,
    costCents: 0,
    paid: 0,
    refunded: 0,
    fields: [],
  };
  // Select solely by published offers, before inspecting any recorded results.
  const eligible = providers.filter((p) => {
    const sample = p.cases[invoice];
    return sample && p.quote <= budget && sample.eta <= deadline;
  });
  const winner = eligible[0];
  if (!winner) {
    if (providers.length === 1) {
      const p = providers[0];
      empty.outcome = !p.cases[invoice]
        ? "No offer"
        : p.quote > budget
          ? "Over budget"
          : "ETA too long";
    }
    return empty;
  }
  const { elapsed, failures } = winner.cases[invoice]!;
  const outcome =
    elapsed === null
      ? "No response"
      : elapsed >= deadline
        ? "Late"
        : failures.length
          ? "Mismatch"
          : "Correct";
  // The three scripted sellers always accept a one-credit counter.
  const price = winner.quote - 1;
  return {
    invoice,
    provider: winner.name,
    eligibleOffers: eligible.length,
    quoteSpread:
      eligible.length > 1
        ? eligible[eligible.length - 1].quote - winner.quote
        : null,
    outcome,
    seconds: Math.min(elapsed ?? deadline, deadline),
    costCents: winner.costCents,
    paid: outcome === "Correct" ? price : 0,
    refunded: outcome === "Correct" ? 0 : price,
    fields: outcome === "Mismatch" ? failures : [],
  };
}

function summarize(name: string, attempts: Attempt[]) {
  const times = attempts
    .flatMap((a) => (a.seconds === null ? [] : [a.seconds]))
    .sort((a, b) => a - b);
  const percentile = (q: number) =>
    times[Math.ceil(times.length * q) - 1] ?? null;
  const total = (key: "paid" | "refunded" | "costCents") =>
    attempts.reduce((sum, a) => sum + a[key], 0);
  const correct = attempts.filter((a) => a.outcome === "Correct").length;
  const mismatches = attempts.filter((a) => a.outcome === "Mismatch").length;
  const timeouts = attempts.filter(
    (a) => a.outcome === "Late" || a.outcome === "No response",
  ).length;
  return {
    name,
    submitted: attempts.length,
    matched: times.length,
    competitive: attempts.filter((a) => a.eligibleOffers >= 2).length,
    correct,
    mismatches,
    timeouts,
    onTime: times.length - timeouts,
    p50: percentile(0.5),
    p95: percentile(0.95),
    costCents: total("costCents"),
    costPerSuccessCents: correct ? total("costCents") / correct : null,
    paid: total("paid"),
    refunded: total("refunded"),
    attempts,
  };
}

export function compare(replay: Replay, budget: number, deadline: number) {
  if (![budget, deadline].every((n) => Number.isSafeInteger(n) && n > 0))
    throw new Error("Use positive whole numbers");
  const providers = [...replay.providers].sort(
    (a, b) => a.quote - b.quote || a.id.localeCompare(b.id),
  );
  const run = (name: string, pool: Provider[]) =>
    summarize(
      name,
      replay.invoices.map((id) => attempt(id, pool, budget, deadline)),
    );
  const direct = providers.map((p) => run(p.name, [p]));
  const routed = run("A2A Exchange", providers);
  const best = direct
    .filter((r) => r.costPerSuccessCents !== null)
    .sort(
      (a, b) =>
        a.costPerSuccessCents! - b.costPerSuccessCents! ||
        b.correct - a.correct,
    )[0];
  return {
    dataset: replay.version,
    simulated: true,
    budget,
    deadlineSeconds: deadline,
    rows: [routed, ...direct],
    baseline: best?.name ?? null,
    betterDirect: direct
      .filter(
        (r) =>
          r.correct >= routed.correct &&
          r.onTime >= routed.onTime &&
          r.mismatches <= routed.mismatches &&
          r.correct > 0 &&
          routed.correct > 0 &&
          r.costCents * routed.correct < routed.costCents * r.correct,
      )
      .map((r) => r.name),
    savingsPercent:
      best && best.costCents > 0 && routed.costPerSuccessCents !== null
        ? 100 * (1 - routed.costPerSuccessCents / best.costPerSuccessCents!)
        : null,
  };
}
