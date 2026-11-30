import { badge, caseHref, html, moment, render } from "./markup.js";
import { segments } from "./lucian-navigation.js";

const filters = [
  ["alerts", "Cảnh báo", "Hồ sơ cảnh báo"],
  ["high", "Mức cao", "Cảnh báo mức cao"],
  ["controls", "Đối chứng", "Hồ sơ đối chứng"],
];

export function overview({ workspace, filter, search, paused }) {
  const counts = {
    alerts: workspace.alerts.length,
    high: workspace.alerts.filter(alert => alert.severity === "HIGH").length,
    controls: workspace.controls.length,
  };
  return html`
    <header class="screen-head overview-head">
      <div><h1 tabindex="-1">Tổng quan vận hành</h1>
        <p class="muted">Ưu tiên hồ sơ cần xác minh theo điểm và mức độ.</p></div>
      <div class="actions">
        <button class="primary" data-action="simulate" ${workspace.phase !== "idle" ? "disabled" : ""}>
          ${workspace.phase === "running" ? "Đang mô phỏng…" : "Chạy mô phỏng"}
        </button>
        <button data-action="reset">Đặt lại demo</button>
      </div>
    </header>
    ${workspace.phase === "running" ? html`<div class="simulation-note">
      <p role="status">${paused ? "Đã tạm dừng cập nhật mô phỏng." : "Đang nhận sự kiện mô phỏng."}</p>
      ${paused ? html`<button data-action="resume">Tiếp tục tải mô phỏng</button>` : ""}
    </div>` : ""}
    <section class="metrics" aria-label="Số liệu phiên hiện tại">
      ${filters.map(([key, , title]) => html`<button data-filter="${key}" class="metric"
        aria-pressed="${filter === key}"><span>${title}</span><strong>${counts[key]}</strong></button>`)}
    </section>
    <div class="overview-grid">
    <section class="surface queue" aria-labelledby="queue-title">
      <div class="queue-head">
        <div><h2 id="queue-title">Hồ sơ cần xem trước</h2>
          <p id="queue-count" class="muted" role="status"></p></div>
        <div class="field search"><label for="case-search">Tìm hồ sơ</label>
          <input id="case-search" type="search" placeholder="Mã, tình huống hoặc tài khoản" value="${search}"></div>
      </div>
      <div class="queue-filters">
        ${segments(filters, filter, "filter", "Lọc hồ sơ")}
      </div>
      <div id="queue-results"></div>
    </section>
    <aside class="surface starter" aria-labelledby="starter-title">
      <h2 id="starter-title">Bắt đầu điều tra</h2>
      <p class="muted">Mở hồ sơ để xem dòng tiền và kiểm chứng từng kết quả.</p>
      ${workspace.alerts.some(alert => alert.id === "A01") ? html`<a class="starter-link" href="${caseHref("A01")}" data-overview-case="A01">
        <span class="starter-id">A01</span><strong>Truy vết dòng tiền</strong><span class="muted">Sai khác thời điểm và dấu hiệu trùng thiết bị</span><span class="starter-arrow" aria-hidden="true">→</span>
      </a>` : ""}
      ${workspace.controls.some(alert => alert.id === "C04") ? html`<a class="starter-link" href="${caseHref("C04")}" data-overview-case="C04">
        <span class="starter-id">C04</span><strong>Đối chiếu cảnh báo giả</strong><span class="muted">Chung IP, thiết bị riêng</span><span class="starter-arrow" aria-hidden="true">→</span>
      </a>` : ""}
    </aside></div>`;
}

const normalize = text => text.toLocaleLowerCase("vi").normalize("NFD")
  .replace(/\p{Diacritic}/gu, "").replaceAll("đ", "d");

export function updateQueue(screen, { workspace, filter, search }) {
  const alerts = filter === "controls" ? workspace.controls : workspace.alerts;
  const query = normalize(search.trim());
  const matches = alerts.filter(alert =>
    (filter !== "high" || alert.severity === "HIGH") &&
    normalize([alert.id, alert.title, alert.root_account_id].join(" ")).includes(query),
  ).sort((a, b) => b.score - a.score || Date.parse(b.as_of) - Date.parse(a.as_of) || a.id.localeCompare(b.id));
  screen.querySelector("#queue-count").textContent = `${matches.length} hồ sơ · Thời gian GMT+7`;
  screen.querySelectorAll("[data-filter]").forEach(button => {
    button.setAttribute("aria-pressed", String(button.dataset.filter === filter));
  });
  render(screen.querySelector("#queue-results"), matches.length ? html`
    <table class="queue-table" role="table" aria-label="Hồ sơ cần xem trước">
      <thead role="rowgroup"><tr role="row">
        <th scope="col">Mã</th><th scope="col">Tình huống</th><th scope="col">Tài khoản gốc</th>
        <th scope="col" class="number">Điểm</th><th scope="col">Mức độ</th><th scope="col">Ghi nhận</th>
      </tr></thead>
      <tbody role="rowgroup">${matches.map(alert => html`
        <tr role="row" data-case="${alert.id}">
          <td role="cell" class="case-id"><code>${alert.id}</code></td>
          <td role="cell" class="case-name"><a href="${caseHref(alert.id)}">${alert.title}</a>
            ${alert.origin === "simulator" ? html`<span class="simulation-label">Mô phỏng</span>` : ""}</td>
          <td role="cell" class="case-account"><code>${alert.root_account_id}</code></td>
          <td role="cell" class="number case-score"><strong>${alert.score}</strong><span class="muted">/100</span></td>
          <td role="cell" class="case-level">${badge(alert.severity)}</td>
          <td role="cell" class="case-time muted"><time datetime="${alert.as_of}">${moment(alert.as_of)}</time></td>
        </tr>`)}</tbody>
    </table>` : html`<p class="empty">${query ? "Không tìm thấy hồ sơ phù hợp." : "Chưa có hồ sơ trong nhóm này."}</p>`);
}
