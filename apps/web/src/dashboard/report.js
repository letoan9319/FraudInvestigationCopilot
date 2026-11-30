import { badge, html, intents, moment, money } from "./markup.js";

const origins = { seed: "Hồ sơ mẫu", simulator: "Mô phỏng", control: "Hồ sơ đối chứng" };
const metadata = (label, value) => html`<div><dt>${label}</dt><dd>${value}</dd></div>`;

export function reportPanel({ report, view, plan, raw }) {
  const alert = view.alert;
  const evidence = view.evidence.filter(item => report.evidence_ids.includes(item.id))
    .sort((a, b) => Date.parse(a.ts) - Date.parse(b.ts));
  return html`<section class="surface report" aria-labelledby="report-title">
    <header class="report-actions">
      <h2 id="report-title" tabindex="-1">Bản nháp SAR</h2>
      <div class="actions">
        <button data-action="toggle-report">${raw ? "Xem bản trình bày" : "Xem Markdown gốc"}</button>
        <button data-action="download">Tải Markdown</button>
        <button data-action="print">In / Lưu PDF</button>
        <button data-action="close-report">Đóng bản nháp</button>
      </div>
    </header>
    <pre class="report-md" ${raw ? "" : "hidden"}>${report.markdown}</pre>
    <article class="report-sheet" ${raw ? "hidden" : ""}>
      <p class="sar-banner">Bản nháp nội bộ · Dữ liệu giả lập · Chờ chuyên viên duyệt</p>
      <header class="sar-header">
        <p class="sar-kicker">Báo cáo giao dịch đáng ngờ (SAR)</p>
        <h3>${report.title}</h3><p class="sar-subtitle">${alert.title}</p>
        <p class="sar-context">${view.reported_context}</p>
      </header>
      <dl class="sar-meta-grid">
        ${metadata("Mã hồ sơ", html`<code>${alert.id}</code> · ${origins[alert.origin]}`)}
        ${metadata("Điểm ưu tiên và mức độ", html`<strong>${alert.score}/100</strong> ${badge(alert.severity)}`)}
        ${metadata("Phạm vi truy vấn", html`${intents[plan?.intent ?? "case_summary"]} · <code>${plan?.root_account_id ?? alert.root_account_id}</code> · ${plan?.window_hours ?? 24} giờ · ${plan?.max_hops ?? 3} chặng`)}
        ${metadata("Mốc phân tích", `${moment(alert.as_of)} GMT+7`)}
        ${metadata("Phiên bản dữ liệu", html`<code>${report.snapshot_revision}</code>`)}
        ${metadata("Bộ phát hiện", "rules-v1")}
      </dl>
      <section class="sar-section">
        <h4>Dấu hiệu phát hiện</h4>
        ${view.findings.length ? html`<ul class="sar-findings">${view.findings.map(item => html`
          <li class="sar-finding">${item.text} · ${item.points > 0 ? "+" : ""}${item.points} điểm
            <div class="sar-finding-ids">${item.evidence_ids.map(id => html`<code>${id}</code>`)}</div></li>`)}</ul>`
          : html`<p class="sar-empty">Chưa thấy dấu hiệu phù hợp trong phạm vi đã chọn.</p>`}
      </section>
      <section class="sar-section">
        <h4>Trình tự sự kiện</h4>
        ${evidence.length ? html`<div class="sar-table-wrap"><table class="sar-table">
          <thead><tr><th scope="col">Thời gian GMT+7</th><th scope="col">Mã</th><th scope="col">Loại</th>
            <th scope="col">Luồng thực thể</th><th scope="col" class="num-col">Số tiền / Ghi chú</th></tr></thead>
          <tbody>${evidence.map(item => html`<tr><td>${moment(item.ts)}</td><td><code>${item.id}</code></td>
            <td>${item.label}</td><td><code>${item.entity_ids.join(" → ")}</code></td>
            <td class="num-col">${item.amount_vnd != null ? money(item.amount_vnd)
              : item.kind === "ip_event" ? "Ngữ cảnh mạng · 0 điểm" : "—"}</td></tr>`)}</tbody>
        </table></div>` : html`<p class="sar-empty">Chưa có sự kiện trong phạm vi đã chọn.</p>`}
        ${view.graph.truncated ? html`<p class="sar-note">Đã giới hạn phạm vi kết quả.</p>` : ""}
      </section>
      <section class="sar-section sar-verify">
        <h4>Việc cần xác minh</h4>
        <ul><li>Đối chiếu giao dịch gốc và lời trình báo.</li>
          <li>Xác minh người sử dụng thiết bị trước khi bàn giao nhận định.</li></ul>
        <div class="sar-signoff">
          <div><span>Chuyên viên lập báo cáo</span><strong>Chờ ký duyệt nội bộ</strong></div>
          <div><span>Quản lý phê duyệt</span><strong>Chờ xác nhận</strong></div>
        </div>
      </section>
    </article>
  </section>`;
}

export function downloadReport(report) {
  const url = URL.createObjectURL(new Blob([report.markdown], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = report.filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
