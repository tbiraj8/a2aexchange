import assert from "node:assert/strict";
import test from "node:test";
import { createLookupTracker } from "../src/job-lookup.ts";

test("poll for A cannot cancel delayed click on B or overwrite B after it opens", async () => {
  const tracker = createLookupTracker();
  let shown = "";
  let page = 0;

  function open(jobId) {
    tracker.select(jobId);
    shown = jobId;
    page = 0;
  }

  // Open A from the ledger, then return to the ledger.
  open("job-a");
  page = 2;

  let resolveB;
  const loadB = new Promise((resolve) => {
    resolveB = resolve;
  });
  let resolveLatePollA;
  const latePollA = new Promise((resolve) => {
    resolveLatePollA = resolve;
  });

  // User clicks B (delayed past a 3-second poll).
  const clickB = tracker.beginClick();
  const clickPromise = loadB.then((id) => {
    if (tracker.shouldApplyClick(clickB)) open(id);
  });

  // A poll for A completes before B — it may update A, and must NOT cancel B.
  const fastPollA = tracker.beginPoll(tracker.selectedId);
  assert.equal(tracker.shouldApplyPoll(fastPollA), true);
  assert.equal(tracker.shouldApplyClick(clickB), true);

  // Another poll for A starts while B is pending and finishes AFTER B opens.
  const latePoll = tracker.beginPoll(tracker.selectedId);
  const pollPromise = latePollA.then((id) => {
    if (tracker.shouldApplyPoll(latePoll)) shown = id;
  });

  // Now B finishes and opens.
  resolveB("job-b");
  await clickPromise;
  assert.equal(shown, "job-b");
  assert.equal(page, 0);
  assert.equal(tracker.selectedId, "job-b");

  // Late poll response for A arrives and must NOT overwrite B.
  resolveLatePollA("job-a");
  await pollPromise;
  assert.equal(shown, "job-b");
  assert.equal(tracker.selectedId, "job-b");
});

test("newer click C supersedes older click B", () => {
  const tracker = createLookupTracker();
  tracker.select("job-a");

  const clickB = tracker.beginClick();
  const clickC = tracker.beginClick();
  assert.equal(tracker.shouldApplyClick(clickB), false);
  assert.equal(tracker.shouldApplyClick(clickC), true);
});
