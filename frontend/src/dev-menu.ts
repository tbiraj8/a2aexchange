import { mountAppearance } from "./theme";
import "./dev-menu.css";
const menu = document.querySelector<HTMLDetailsElement>(".dev-menu");
const mobile = window.matchMedia("(max-width: 850px)");
if (menu) {
  const closeOutside = (event: Event) => {
    if (!menu.contains(event.target as Node)) menu.open = false;
  };
  document.addEventListener("click", closeOutside);
  document.addEventListener("focusin", (event) => {
    // Collapsing an inline submenu on focus moves the target before pointerup.
    if (mobile.matches && menu.closest("nav")?.contains(event.target as Node))
      return;
    closeOutside(event);
  });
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

const nav = document.querySelector("header nav");
if (nav) {
  const toggle = document.createElement("button");
  toggle.className = "menu-toggle";
  toggle.setAttribute("aria-controls", "main-navigation");
  nav.id = "main-navigation";
  const appearance = document.createElement("span");
  nav.before(appearance, toggle);
  mountAppearance(appearance);
  const setOpen = (open: boolean) => {
    toggle.setAttribute("aria-expanded", String(open));
    toggle.textContent = open ? "Close" : "Menu";
    toggle.setAttribute("aria-label", toggle.textContent);
    if (!open && menu) menu.open = false;
  };
  setOpen(false);
  toggle.addEventListener("click", () =>
    setOpen(toggle.getAttribute("aria-expanded") !== "true"),
  );
  nav.addEventListener("click", (e) => {
    if (e.target instanceof Element && e.target.closest("a")) setOpen(false);
  });
  document.addEventListener(
    "keydown",
    (e) => {
      if (
        e.key === "Escape" &&
        toggle.getAttribute("aria-expanded") === "true" &&
        !menu?.open
      ) {
        setOpen(false);
        toggle.focus();
      }
    },
    true,
  );
  for (const event of ["click", "focusin"])
    document.addEventListener(event, (e) => {
      if (
        e.target instanceof Node &&
        !nav.contains(e.target) &&
        !toggle.contains(e.target)
      )
        setOpen(false);
    });
  mobile.addEventListener("change", () => setOpen(false));
}
