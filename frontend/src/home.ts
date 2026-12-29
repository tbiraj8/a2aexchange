function redirectLegacyWorkspace() {
  if (location.hash === "#workspaces") location.replace("/demo#workspaces");
}

// A fragment change on the already loaded homepage does not rerun this module.
window.addEventListener("hashchange", redirectLegacyWorkspace);
redirectLegacyWorkspace();

// Use the same draft for mail apps and webmail. Keep the mailto links usable
// even when JavaScript or clipboard access is unavailable.
function enablePilotCopy() {
  const panel = document.querySelector<HTMLElement>(".pilot-copy");
  const status = panel?.querySelector('[role="status"]');
  const manual = panel?.querySelector("textarea");
  if (!panel || !status || !manual) return;

  let latestCopy = 0;
  for (const option of document.querySelectorAll<HTMLElement>(
    ".pilot-option",
  )) {
    const link = option.querySelector("a");
    const button = option.querySelector("button");
    if (!link || !button) continue;
    const url = new URL(link.href);
    const subject = url.searchParams.get("subject");
    const body = url.searchParams.get("body");
    if (!subject || !body) continue;
    const draft = `To: ${url.pathname}\nSubject: ${subject}\n\n${body}`;
    button.hidden = false;
    button.addEventListener("click", async () => {
      const request = ++latestCopy;
      panel.hidden = false;
      manual.hidden = true;
      status.textContent = "";
      try {
        await navigator.clipboard.writeText(draft);
        if (request !== latestCopy) return;
        status.textContent = `Copied “${subject}”. Paste into your email app and review before sending.`;
      } catch {
        if (request !== latestCopy) return;
        status.textContent = "Select and copy this draft into your email app.";
        manual.value = draft;
        manual.hidden = false;
        manual.focus();
        manual.select();
      }
    });
  }
}

enablePilotCopy();
