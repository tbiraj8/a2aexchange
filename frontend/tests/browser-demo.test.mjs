import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const vectors = JSON.parse(
  readFileSync(
    new URL("../../tests/fixtures/contract_vectors.json", import.meta.url),
    "utf8",
  ),
);
const invoices = JSON.parse(
  readFileSync(
    new URL("../../tests/fixtures/invoices.json", import.meta.url),
    "utf8",
  ),
);

globalThis.__DEMO_DOCS__ = invoices;
const { parseUsdCents, simulate } = await import("../src/browser-demo.ts");

test("parseUsdCents handles whole dollars, tenths, and cents", () => {
  assert.equal(parseUsdCents("Total due USD 17"), 1700);
  assert.equal(parseUsdCents("Total due USD 17.3"), 1730);
  assert.equal(parseUsdCents("Total due USD 17.34"), 1734);
  assert.equal(parseUsdCents("  Total due USD 0.05  "), 5);
});

test("parseUsdCents rejects malformed totals", () => {
  assert.throws(() => parseUsdCents("Total due EUR 17.34"));
  assert.throws(() => parseUsdCents("Total due USD 17.345"));
  assert.throws(() => parseUsdCents("Amount 17.34"));
});

test("simulate returns existing job on identical retry and throws on conflict", () => {
  const order = {
    request_id: "11111111-1111-4111-8111-111111111111",
    ...vectors.idempotency.base_order,
    scenario: vectors.idempotency.default_scenario,
  };
  const first = simulate("jobs", order);
  const replay = simulate("jobs", { ...order });
  assert.equal(replay.id, first.id);

  for (const override of vectors.idempotency.conflicting_overrides) {
    assert.throws(
      () => simulate("jobs", { ...order, ...override }),
      /Request ID already used/,
    );
  }
});

test("simulate matches shared contract vectors", () => {
  const realNow = Date.now;
  let fakeNow = Date.parse("2026-01-01T00:00:00.000Z");
  Date.now = () => fakeNow;
  try {
    for (const vector of vectors.matching_and_settlement) {
      fakeNow += 120_000;
      const submitted = simulate("jobs", {
        request_id: crypto.randomUUID(),
        invoice_id: vector.invoice_id,
        budget: vector.budget,
        deadline_seconds: vector.deadline_seconds,
        scenario: vector.scenario,
      });
      fakeNow += (vector.deadline_seconds + 10) * 1000;
      const snapshot = simulate("snapshot");
      const settled = snapshot.jobs.find((j) => j.id === submitted.id);
      assert.equal(settled.state, vector.expected_state, vector.name);
      assert.equal(
        settled.seller || null,
        vector.expected_seller,
        vector.name,
      );
      assert.equal(settled.price, vector.expected_credits, vector.name);
    }
  } finally {
    Date.now = realNow;
  }
});
