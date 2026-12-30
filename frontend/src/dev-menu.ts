import "./dev-menu.css";
const menu = document.querySelector<HTMLDetailsElement>(".dev-menu");
if (menu) {
  const closeOutside = (event: Event) => {
    if (!menu.contains(event.target as Node)) menu.open = false;
  };
  document.addEventListener("click", closeOutside);
  document.addEventListener("focusin", closeOutside);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && menu.open) {
      menu.open = false;
      menu.querySelector("summary")?.focus();
    }
  });
  menu.querySelector("div")?.addEventListener("click", () => {
    menu.open = false;
  });
}

const contents = document.querySelector(".guide aside");
if (contents) {
  const toggle = document.createElement("button");
  toggle.className = "contents-toggle";
  toggle.textContent = "On this page";
  toggle.setAttribute("aria-expanded", "false");
  toggle.addEventListener("click", () => {
    const expanded = toggle.getAttribute("aria-expanded") === "true";
    toggle.setAttribute("aria-expanded", String(!expanded));
  });
  contents.prepend(toggle);
}
