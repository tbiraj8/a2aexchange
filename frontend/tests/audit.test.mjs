import test from "node:test";
import assert from "node:assert/strict";
import { refreshAudit, appendAudit } from "../src/audit.ts";

const rows = (newest, count) =>
  Array.from({ length: count }, (_, index) => ({ id: newest - index }));
const history = (newest) => async (before) => {
  const top = before == null ? newest : before - 1;
  return {
    events: rows(top, Math.min(top, 50)),
    next_before_id: top > 50 ? top - 49 : null,
  };
};

for (const oldest of [1, 21]) {
  test(`audit bridges a burst of 51 events with oldest loaded ID ${oldest}`, async () => {
    const start = history(oldest + 99);
    const first = await start();
    const loaded = appendAudit(first, await start(first.next_before_id));
    const newest = oldest + 150;
    const updated = await refreshAudit(loaded, history(newest));
    assert.deepEqual(updated.events, rows(newest, 151));
    assert.equal(updated.next_before_id, loaded.next_before_id);
    if (updated.next_before_id) {
      const older = await history(newest)(updated.next_before_id);
      assert.deepEqual(
        appendAudit(updated, older).events,
        rows(newest, newest),
      );
    }
  });
}

test("audit retains overlapping rows once and orders by ID despite gaps", async () => {
  const current = { events: [{ id: 8 }, { id: 3 }], next_before_id: 3 };
  const page = {
    events: [{ id: 12 }, { id: 8 }, { id: 7 }],
    next_before_id: 7,
  };
  const result = await refreshAudit(current, async () => page);
  assert.deepEqual(
    result.events.map((e) => e.id),
    [12, 8, 7, 3],
  );
  assert.equal(result.next_before_id, 3);
  assert.deepEqual(
    appendAudit(result, {
      events: [{ id: 3 }, { id: 1 }],
      next_before_id: null,
    }).events.map((e) => e.id),
    [12, 8, 7, 3, 1],
  );
});

test("audit tolerates empty history and refuses a stuck cursor", async () => {
  const empty = { events: [], next_before_id: null };
  assert.deepEqual(await refreshAudit(empty, history(0)), empty);
  const current = await history(30)();
  await assert.rejects(
    refreshAudit(current, async () => history(155)()),
    /did not advance/,
  );
  assert.equal(current.events.length, 30);
});

test("a large burst stops after three pages with a resumable cursor", async () => {
  let requests = 0;
  const next = await refreshAudit(await history(10)(), async (before) => {
    requests++;
    return history(400)(before);
  });
  assert.equal(requests, 3);
  assert.deepEqual(next.events, rows(400, 150));
  assert.equal(next.next_before_id, 251);
  assert.equal((await history(400)(next.next_before_id)).events[0].id, 250);
});
