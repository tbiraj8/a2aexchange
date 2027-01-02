import { runExample } from "./browser-demo";
import type { Job } from "./main";

export function describeTrade(job: Job) {
  const seller = job.bids.find((bid) => bid.id === job.seller);
  if (!seller) return { title: job.reason, detail: "No credits moved." };
  const total = job.delivery.find((field) => field.field === "total_cents");
  const usd = (cents: number | string) =>
    "$" + (Number(cents) / 100).toFixed(2);
  const paid = job.state === "PAID";
  const detail = paid
    ? "All three fields matched before the deadline."
    : total && !total.ok
      ? "The seller reported " +
        usd(total.actual) +
        " instead of " +
        usd(total.expected) +
        "."
      : "No result arrived before the deadline.";
  return {
    title: paid
      ? job.price + " credits paid to " + seller.name
      : job.price + " credits refunded",
    detail:
      seller.name +
      " quoted " +
      seller.quote +
      " credits and accepted " +
      job.price +
      ". " +
      detail,
  };
}

export function showExample() {
  const showcase = document.querySelector<HTMLElement>(".showcase")!;
  const offers = document.querySelector<HTMLTableSectionElement>("#offers")!;
  const outcome = document.querySelector<HTMLElement>("#outcome")!;
  const flow = document.querySelector<HTMLElement>(".flow")!;
  const scenarios = flow.querySelectorAll<HTMLButtonElement>("[data-result]");
  // Run each comparison once so toggling between scenarios never spends more credits.
  for (const control of showcase.querySelectorAll<HTMLInputElement>("input")) {
    const { job } = runExample({
      invoice_id: "demo-01",
      budget: 10,
      deadline_seconds: 30,
      scenario: control.value,
      request_id: "example-" + control.value,
    });
    if (control.checked) {
      for (const bid of job.bids) {
        const row = offers.insertRow();
        const won = bid.id === job.seller;
        row.classList.toggle("winner", won);
        const node = document.createElement("div");
        node.classList.toggle("chosen", won);
        const quote = document.createElement("small");
        quote.textContent = bid.quote + " cr · " + bid.eta + "s";
        node.append(bid.name, quote);
        flow.querySelector("#sellers")!.append(node);
        if (won) {
          flow.querySelector("#agreement")!.textContent =
            `${bid.name} accepted a counteroffer of ${job.price} credits.`;
        }
        const reason = won
          ? "Accepted " + job.price + " cr"
          : bid.eta > job.deadline_seconds
            ? "Too slow"
            : "Over budget";
        for (const value of [
          bid.name,
          bid.quote + " cr",
          bid.eta + "s",
          reason,
        ])
          row.insertCell().textContent = value;
      }
    }
    function render() {
      const { title, detail } = describeTrade(job);
      flow.querySelector("#receipt")!.textContent = title;
      for (const button of scenarios) {
        button.setAttribute(
          "aria-pressed",
          String(button.dataset.result === control.value),
        );
      }
      outcome.querySelector("strong")!.textContent = title;
      outcome.querySelector("p")!.textContent = detail;
      outcome.classList.toggle("refund", job.state === "REFUNDED");
    }
    const scenario = flow.querySelector<HTMLButtonElement>(
      `[data-result="${control.value}"]`,
    )!;
    scenario.addEventListener("click", () => control.click());
    if (control.checked) render();
    control.addEventListener("change", render);
  }
  flow.hidden = false;
  showcase.hidden = false;
}
