import { runExample, simulate } from "./browser-demo";

const invoice = document.querySelector<HTMLSelectElement>("#invoice")!;
for (const item of simulate("invoices") as { id: string; document: string }[]) {
  invoice.add(new Option(item.document.split("\n")[0], item.id));
}
const budget = document.querySelector<HTMLInputElement>("#budget")!;
const deadline = document.querySelector<HTMLInputElement>("#deadline")!;
const scenario = document.querySelector<HTMLSelectElement>("#scenario")!;
const payload = document.querySelector("#payload")!;
const result = document.querySelector("#result")!;
const copy = document.querySelector<HTMLButtonElement>("#copy")!;
const run = document.querySelector<HTMLButtonElement>("#run")!;
function build() {
  copy.textContent = "Copy JSON";
  const valid = budget.validity.valid && deadline.validity.valid;
  run.disabled = copy.disabled = !valid;
  if (!valid) {
    payload.textContent = "Use whole credits (1–100) and seconds (1–600).";
    return;
  }
  const data = {
    invoice_id: invoice.value,
    budget: budget.valueAsNumber,
    deadline_seconds: deadline.valueAsNumber,
  };
  const messageId = crypto.randomUUID();
  payload.textContent = JSON.stringify(
    {
      message: { messageId, role: "ROLE_USER", parts: [{ data }] },
      configuration: { returnImmediately: true },
    },
    null,
    2,
  );
  return { ...data, scenario: scenario.value, request_id: messageId };
}
build();
for (const control of [invoice, budget, deadline, scenario])
  control.addEventListener("input", () => {
    build();
    result.textContent = "Run the trade to check the new terms.";
  });
run.addEventListener("click", () => {
  const order = build();
  if (!order) return;
  const { job, available } = runExample(order);
  document.querySelector("#balance")!.textContent = available + " available";
  const heading = document.createElement("strong");
  heading.textContent = job.state + " · " + job.reason;
  const prices = document.createElement("p");
  prices.textContent = job.bids
    .map((b) => b.name + " " + b.quote + " cr / " + b.eta + "s")
    .join(" · ");
  result.replaceChildren(
    heading,
    prices,
    job.price
      ? job.price +
          " credits " +
          (job.state === "PAID"
            ? "paid to " + job.seller
            : "returned to buyer") +
          ". Zero held."
      : "No credits moved.",
  );
});
copy.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(payload.textContent!);
    copy.textContent = "Copied";
  } catch {
    const range = document.createRange();
    range.selectNodeContents(payload);
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
    copy.textContent = "Selected · copy manually";
  }
});
