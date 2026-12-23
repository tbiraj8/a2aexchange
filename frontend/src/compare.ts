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

export const strategies = {
  best_value: "Best Value",
  cheapest: "Cheapest",
  fastest: "Fastest",
  highest_quality: "Highest Quality",
  custom: "Custom",
};
export type Strategy = keyof typeof strategies;
export const defaults = { quality: 60, cost: 30, speed: 10 };
type Weights = typeof defaults;
type History = Map<string, { paid: number; samples: number }>;

function attempt(
  invoice: string,
  providers: Provider[],
  budget: number,
  deadline: number,
  weights: Weights,
  history: History,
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
  // Score before examining this invoice's result. The pool is sorted by quote and ID.
  const score = (p: Provider) => {
    const { paid, samples } = history.get(p.id) ?? { paid: 0, samples: 0 };
    return (
      (weights.quality * (paid + 2)) / (samples + 4) +
      weights.cost * (1 - p.quote / budget) +
      weights.speed * (1 - p.cases[invoice]!.eta / deadline)
    );
  };
  let winner = eligible[0];
  for (const p of eligible.slice(1)) {
    if (score(p) > score(winner) + 1e-12) winner = p;
  }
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
  const previous = history.get(winner.id) ?? { paid: 0, samples: 0 };
  history.set(winner.id, {
    paid: previous.paid + Number(outcome === "Correct"),
    samples: previous.samples + 1,
  });
  return {
    invoice,
    provider: winner.name,
    eligibleOffers: eligible.length,
    quoteSpread:
      eligible.length > 1
        ? eligible[eligible.length - 1].quote - eligible[0].quote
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

export function compare(
  replay: Replay,
  budget: number,
  deadline: number,
  strategy: Strategy = "best_value",
  custom: Weights = defaults,
) {
  if (![budget, deadline].every((n) => Number.isSafeInteger(n) && n > 0))
    throw new Error("Use positive whole numbers");
  const providers = [...replay.providers].sort(
    (a, b) => a.quote - b.quote || a.id.localeCompare(b.id),
  );
  const values = [custom.quality, custom.cost, custom.speed];
  if (
    !values.every((v) => Number.isInteger(v) && v >= 0) ||
    values.reduce((a, b) => a + b, 0) !== 100
  ) {
    if (strategy === "custom")
      throw Error("Custom percentages must total 100.");
    custom = defaults;
  }
  const weights = {
    best_value: defaults,
    cheapest: { quality: 0, cost: 100, speed: 0 },
    fastest: { quality: 0, cost: 0, speed: 100 },
    highest_quality: { quality: 100, cost: 0, speed: 0 },
    custom,
  };
  const run = (name: string, pool: Provider[], priorities: Weights) => {
    const history: History = new Map();
    return summarize(
      name,
      replay.invoices.map((id) =>
        attempt(id, pool, budget, deadline, priorities, history),
      ),
    );
  };
  const direct = providers.map((p) => run(p.name, [p], weights.cheapest));
  const routes = [
    strategy,
    ...(Object.keys(strategies) as Strategy[]).filter((k) => k !== strategy),
  ].map((k) => run(strategies[k], providers, weights[k]));
  const routed = routes[0];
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
    strategy,
    weights,
    rows: [...routes, ...direct],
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
