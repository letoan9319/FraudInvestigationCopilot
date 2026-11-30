// Lucian UX/UI Prompt #028 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#028
import { html } from "./markup.js";
import "./composer.css";

const MAX = 500;

export function composer(question) {
  return html`<div class="ux u028">
    <label for="question">Câu hỏi tiếng Việt</label>
    <div class="u028-box">
      <textarea class="u028-ta" id="question" rows="1" aria-describedby="question-limit"
        placeholder="Bạn muốn kiểm tra điều gì?">${question}</textarea>
      <div class="u028-foot">
        <span class="u028-ring" aria-hidden="true">
          <svg viewBox="0 0 30 30"><circle class="bg" cx="15" cy="15" r="12"></circle><circle class="fg" cx="15" cy="15" r="12"></circle></svg>
          <span class="u028-left"></span>
        </span>
        <span class="u028-sep" aria-hidden="true"></span>
        <button class="primary u028-send" type="submit" disabled>Phân tích</button>
      </div>
    </div>
    <span class="u028-sr" id="question-limit">Tối đa ${MAX} ký tự.</span>
    <span class="u028-sr" role="status"></span>
  </div>`;
}

export function syncComposer(form) {
  if (!form) return;
  const root = form.querySelector(".u028");
  const field = root.querySelector(".u028-ta");
  const height = field.style.height || "24px";
  field.style.transition = "none";
  field.style.height = "24px";
  const needed = Math.max(24, field.scrollHeight);
  field.style.height = height;
  void field.offsetHeight;
  field.style.transition = "";
  field.style.height = `${Math.min(144, needed)}px`;
  field.style.overflowY = needed > 144 ? "auto" : "hidden";

  const length = [...field.value].length;
  const remaining = MAX - length;
  const over = root.classList.contains("is-over");
  root.style.setProperty("--p", Math.min(1, length / MAX).toFixed(3));
  root.classList.toggle("is-near", remaining <= 20);
  root.classList.toggle("is-over", remaining < 0);
  root.querySelector(".u028-left").textContent = remaining;
  root.querySelector(".u028-send").disabled = !field.value.trim() || remaining < 0;
  const status = root.querySelector('[role="status"]');
  if (remaining < 0 && !over) status.textContent = "Câu hỏi vượt quá giới hạn ký tự.";
  else if (remaining === 20 || remaining === 0) status.textContent = `Còn ${remaining} ký tự.`;
  else if (over && remaining > 0) status.textContent = "";
}
