import assert from "node:assert/strict";
import { test } from "node:test";
import replay from "../src/replay.json" with { type: "json" };
import { compare } from "../src/compare.ts";

test("same inputs and limits for all strategies, including failed costs", () => {
  const report = compare(replay, 11, 30, "cheapest");
  assert.deepEqual(report, compare(replay, 11, 30, "cheapest"));
  for (const row of report.rows) {
    assert.deepEqual(
      row.attempts.map((a) => a.invoice),
      replay.invoices,
    );
    assert.equal(row.matched, row.onTime + row.timeouts);
  }
  const [r] = report.rows;
  assert.deepEqual(
    [
      r.correct,
      r.p50,
      r.p95,
      r.timeouts,
      r.costCents,
      r.costPerSuccessCents,
      r.paid,
      r.refunded,
    ],
    [6, 24, 30, 2, 60, 10, 39, 24],
  );
  assert.equal(report.baseline, "Budget");
  assert.equal(report.savingsPercent, -50);
  assert.equal(r.competitive, 9);
  assert.equal(r.attempts[0].quoteSpread, 5);
  assert.equal(r.attempts[5].eligibleOffers, 1);
  assert.equal(r.attempts[5].provider, "Priority");
  assert.equal(r.attempts[6].outcome, "No response");
  assert.deepEqual(r.attempts[2].fields, ["total_cents"]);
});

test("quote cap precedes counter, equality at deadline refunds", () => {
  const blocked = compare(replay, 5, 60);
  assert.equal(blocked.baseline, null);
  for (const r of blocked.rows) {
    assert.deepEqual(
      [r.matched, r.p50, r.costCents, r.costPerSuccessCents, r.refunded],
      [0, null, 0, null, 0],
    );
  }
  const [r] = compare(replay, 6, 24).rows;
  assert.equal(r.attempts[0].outcome, "Late");
  assert.equal(r.attempts[0].refunded, 5);
  assert.equal(r.attempts[4].outcome, "No match");
  assert.equal(r.costPerSuccessCents, null);
  assert.throws(() => compare(replay, 0, 30));
  assert.throws(() => compare(replay, 10, 1.5));
});

test("ties use seller ID even when later seller would succeed", () => {
  const data = structuredClone(replay);
  data.providers.reverse();
  for (const p of data.providers) p.quote = 8;
  const [r] = compare(data, 8, 60, "cheapest").rows;
  assert.equal(r.attempts[2].provider, "Budget");
  assert.equal(r.attempts[2].outcome, "Mismatch");
});

test("a cheaper direct provider must also preserve quality and timeliness", () => {
  for (const budget of [10, 11]) {
    const result = compare(replay, budget, 30, "cheapest");
    assert.equal(result.baseline, "Budget");
    assert.deepEqual(result.betterDirect, ["Standard"]);
  }
  assert.deepEqual(compare(replay, 10, 60).betterDirect, []);
  assert.deepEqual(compare(replay, 5, 30).betterDirect, []);
});

test("betterDirect excludes cheaper providers with more mismatches", () => {
  const data = {
    version: "test",
    invoices: ["i1", "i2", "i3"],
    providers: [
      {
        id: "S01",
        name: "Budget",
        quote: 6,
        costCents: 10,
        cases: {
          i1: { eta: 1, elapsed: 1, failures: [] },
          i2: { eta: 99, elapsed: 99, failures: [] },
          i3: { eta: 1, elapsed: 30, failures: [] },
        },
      },
      {
        id: "S02",
        name: "Standard",
        quote: 8,
        costCents: 1,
        cases: {
          i1: { eta: 1, elapsed: 1, failures: ["total_cents"] },
          i2: { eta: 1, elapsed: 1, failures: [] },
          i3: { eta: 1, elapsed: 1, failures: [] },
        },
      },
    ],
  };
  const result = compare(data, 10, 30, "cheapest");
  const routed = result.rows.find((r) => r.name === "Cheapest");
  const std = result.rows.find((r) => r.name === "Standard");
  assert.equal(std.correct, 2);
  assert.equal(routed.correct, 2);
  assert.equal(std.onTime, 3);
  assert.equal(routed.onTime, 2);
  assert.ok(std.mismatches > routed.mismatches);
  assert.ok(std.costCents * routed.correct < routed.costCents * std.correct);
  assert.deepEqual(result.betterDirect, []);
});

test("all policies match the Python replay and direct attempts stay fixed", () => {
  const r = compare(replay, 11, 30);
  assert.deepEqual(
    r.rows.map((row) => [row.name, row.correct]),
    [
      ["Best Value", 7],
      ["Cheapest", 6],
      ["Fastest", 9],
      ["Highest Quality", 8],
      ["Custom", 7],
      ["Budget", 3],
      ["Standard", 7],
      ["Priority", 9],
    ],
  );
  const custom = compare(replay, 11, 30, "custom", {
    quality: 0,
    speed: 100,
    cost: 0,
  });
  assert.deepEqual(custom.rows[0].attempts, r.rows[2].attempts);
  assert.deepEqual(custom.rows.slice(5), r.rows.slice(5));
  assert.throws(() =>
    compare(replay, 10, 30, "custom", { quality: 0, speed: 1, cost: 0 }),
  );
});

test("incomplete custom weights cannot block fastest routing", () => {
  const report = compare(replay, 11, 30, "fastest", {
    quality: NaN,
    cost: 30,
    speed: 10,
  });
  assert.deepEqual(report, compare(replay, 11, 30, "fastest"));
});
