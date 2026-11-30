const entities = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

class Markup {
  constructor(value) {
    this.value = value;
  }
}

function serialize(value) {
  if (value instanceof Markup) return value.value;
  if (Array.isArray(value)) return value.map(serialize).join("");
  return String(value ?? "").replace(/[&<>"']/g, character => entities[character]);
}

export function html(strings, ...values) {
  return new Markup(strings.reduce((result, part, index) => result + serialize(values[index - 1]) + part));
}

export function render(element, markup) {
  element.innerHTML = markup.value;
}

export const severity = { LOW: "Thấp", MEDIUM: "Trung bình", HIGH: "Cao" };
export const intents = {
  trace_flow: "Truy vết dòng tiền",
  shared_device: "Thiết bị chung",
  cycle: "Vòng chuyển tiền",
  case_summary: "Tóm tắt hồ sơ",
};
export const sources = {
  gemini: "AI · Gemini", deepseek: "AI · DeepSeek",
  template: "Câu hỏi mẫu", quick_action: "Thao tác trực tiếp",
};

const dateTime = new Intl.DateTimeFormat("vi-VN", {
  timeZone: "Asia/Ho_Chi_Minh", dateStyle: "short", timeStyle: "short", hour12: false,
});
const number = new Intl.NumberFormat("vi-VN");
export const moment = value => dateTime.format(new Date(value));
export const money = value => number.format(value) + " VND";
export const badge = level => html`<span class="level level-${level}">${severity[level]}</span>`;
export const caseHref = id => `#ho-so/${encodeURIComponent(id)}`;
