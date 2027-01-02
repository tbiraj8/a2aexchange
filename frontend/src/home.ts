import { showExample } from "./trade-example";
function redirectLegacyWorkspace() {
  if (location.hash === "#workspaces") location.replace("/demo#workspaces");
}

// A fragment change on the already loaded homepage does not rerun this module.
window.addEventListener("hashchange", redirectLegacyWorkspace);
redirectLegacyWorkspace();

function enableApplication() {
  const form = document.querySelector<HTMLFormElement>("#application")!;
  const status = document.querySelector<HTMLElement>("#application-status")!;
  const button = form.querySelector("button")!;
  const profile = form.querySelector("select")!;
  const local =
    location.hostname === "127.0.0.1" || location.hostname === "localhost";
  const url = local
    ? "/applications"
    : "https://pilot.a2aexchange.net/applications";
  const note = form.querySelector<HTMLInputElement>("[name=note]")!;
  const drafts = new Map<string, { profile: string; note: string }>();
  let previousRole = "";
  function fields() {
    const role = String(new FormData(form).get("role"));
    if (previousRole) {
      drafts.set(previousRole, { profile: profile.value, note: note.value });
    }
    previousRole = role;
    const seller = role === "seller";
    document.querySelector("#profile-label")!.textContent = seller
      ? "Supported document formats"
      : "Team or monthly invoice volume";
    document.querySelector("#note-label")!.textContent = seller
      ? "Models or API availability"
      : "Current tool or biggest challenge";
    const choices = seller
      ? ["Text", "PDF", "Scans", "Multiple formats"]
      : [
          "AI platform",
          "FinOps",
          "Under 100",
          "100–999",
          "1,000–9,999",
          "10,000+",
        ];
    profile.replaceChildren(
      new Option("Select one", ""),
      ...choices.map((label) => new Option(label, label)),
    );
    const draft = drafts.get(role);
    profile.value = draft?.profile ?? "";
    note.value = draft?.note ?? "";
  }
  fields();
  for (const radio of form.querySelectorAll("[name=role]"))
    radio.addEventListener("change", fields);
  form.hidden = false;
  if (local) status.textContent = "Local test only. Use synthetic details.";
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (button.disabled) return;
    const body = Object.fromEntries(new FormData(form));
    button.disabled = true;
    status.textContent = "Submitting…";
    try {
      const response = await fetch(url, {
        method: "POST",
        credentials: "omit",
        redirect: "error",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...body, consent: body.consent === "on" }),
        signal: AbortSignal.timeout(12000),
      });
      if (response.status === 202) {
        drafts.clear();
        form.reset();
        form.hidden = true;
        status.textContent = local
          ? "Saved locally for testing."
          : "Thank you for your interest. We review one application per email and role. No account has been created.";
        status.focus();
      } else if (response.status === 422)
        status.textContent =
          "Check your name, organization, email and selections, then try again.";
      else if (response.status === 429)
        status.textContent = "Too many requests. Wait a minute and try again.";
      else throw new Error();
    } catch {
      status.textContent =
        "We couldn’t confirm your application. Try again or contact partners@a2aexchange.net.";
    } finally {
      button.disabled = false;
    }
  });
}
enableApplication();
showExample();

const copy = document.querySelector<HTMLButtonElement>(".command button")!;
if (navigator.clipboard) {
  copy.hidden = false;
  copy.addEventListener("click", async () => {
    const command = document.querySelector(".command code")!;
    try {
      await navigator.clipboard.writeText(command.textContent!);
      copy.textContent = "Copied";
    } catch {
      window.getSelection()?.selectAllChildren(command);
      copy.textContent = "Copy manually";
    }
  });
}
