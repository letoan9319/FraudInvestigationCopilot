// Lucian UX/UI Prompt #417 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#417
// Lucian UX/UI Prompt #039 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#039
import { html } from "./markup.js";
import "./lucian-navigation.css";

export function segments(items, selected, kind, label) {
  return html`<div class="ux u039 u039-tabs" role="group" aria-label="${label}">
    <span class="u039-pill" aria-hidden="true" hidden></span>
    ${items.map(([key, text]) => html`<button type="button" class="u039-tab"
      ${kind === "filter" ? html`data-filter="${key}"` : html`data-dock="${key}" aria-controls="dock-${key}"`}
      aria-pressed="${selected === key}">${text}</button>`)}
  </div>`;
}

export function positionPills(root) {
  const current = root.querySelector(".u417-it[aria-current='page']");
  if (current) {
    const list = current.closest(".u417-nav");
    list.style.setProperty("--py", `${current.parentElement.offsetTop}px`);
  }
  for (const segment of root.querySelectorAll(".u039-tabs")) {
    const active = segment.querySelector("[aria-pressed='true']");
    if (!active?.offsetWidth) continue;
    const pill = segment.querySelector(".u039-pill");
    pill.style.setProperty("--x", `${active.offsetLeft}px`);
    pill.style.setProperty("--w", `${active.offsetWidth}px`);
    pill.hidden = false;
  }
}

export function handleNavigationKeys(event) {
  const button = event.target.closest(".u039-tab, .u417-it");
  if (!button) return;
  const segmented = button.classList.contains("u039-tab");
  const keys = segmented ? ["ArrowLeft", "ArrowRight"] : ["ArrowUp", "ArrowDown"];
  const direction = keys.indexOf(event.key);
  if (direction < 0) return;
  const group = button.closest(segmented ? ".u039-tabs" : ".u417-nav");
  const buttons = [...group.querySelectorAll(segmented ? ".u039-tab" : ".u417-it")];
  const next = buttons[(buttons.indexOf(button) + buttons.length + (direction === 0 ? -1 : 1)) % buttons.length];
  event.preventDefault();
  next.focus();
  if (segmented) next.click();
}
