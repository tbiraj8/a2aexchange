import "./theme.css";

const key = "a2aexchange.theme";
const system = window.matchMedia("(prefers-color-scheme: dark)");
function readPreference() {
  try {
    const saved = localStorage.getItem(key);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // Storage can be disabled in private browsing.
  }
  return "system";
}

let preference = readPreference();
function applyTheme() {
  document.documentElement.dataset.theme =
    preference === "system" ? (system.matches ? "dark" : "light") : preference;
  for (const control of document.querySelectorAll<HTMLSelectElement>(
    ".appearance select",
  )) {
    control.value = preference;
    control.parentElement!.title =
      "Appearance · " + control.selectedOptions[0].text;
  }
}
applyTheme();
system.addEventListener("change", applyTheme);
window.addEventListener("storage", (event) => {
  if (event.key === key || event.key === null) {
    preference = readPreference();
    applyTheme();
  }
});
window.addEventListener("pageshow", (event) => {
  if (event.persisted) preference = readPreference();
  applyTheme();
});

export function mountAppearance(container: HTMLElement | null) {
  if (!container || container.childElementCount) return;
  container.className = "appearance";
  container.innerHTML = `
    <svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
      <g class="system"><rect x="2" y="4" width="20" height="14" rx="3"/><path d="M12 18v3m-4 0h8"/></g>
      <g class="light"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/></g>
      <path class="dark" d="M21 14A9.2 9.2 0 0 1 10 3 9.1 9.1 0 1 0 21 14Z"/>
    </svg>
    <select aria-label="Appearance">
      <option value="system">System</option>
      <option value="light">Light</option>
      <option value="dark">Dark</option>
    </select>`;
  const select = container.querySelector("select")!;
  select.addEventListener("change", () => {
    preference = select.value;
    applyTheme();
    try {
      localStorage.setItem(key, preference);
    } catch {
      // The current page can still switch themes.
    }
  });
  applyTheme();
}
