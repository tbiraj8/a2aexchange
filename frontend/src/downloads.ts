/// <reference types="vite/client" />
import buyer from "../../agents/interop/buyer.py?raw";
import python from "../../backend/starters/seller.py?raw";
import typescript from "../../backend/starters/seller.ts?raw";
import license from "../../LICENSE?raw";

for (const [name, source] of Object.entries({
  buyer,
  python,
  typescript,
  license,
})) {
  const link = document.querySelector<HTMLAnchorElement>(
    `[data-file="${name}"]`,
  )!;
  link.href = URL.createObjectURL(
    new Blob([source], { type: "text/plain;charset=utf-8" }),
  );
}
