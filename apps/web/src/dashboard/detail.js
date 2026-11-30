import { composer } from "./composer.js";
import { segments } from "./lucian-navigation.js";
import { explanations } from "./explanations.js";
import { badge, html, intents, moment, money, sources } from "./markup.js";

export const mobilePanels = [
  ["flow", "Đồ thị"], ["assistant", "Trợ lý"], ["evidence", "Bằng chứng"],
];
export const dockPanels = [
  ["timeline", "Giao dịch"], ["explain", "Giải trình"], ["findings", "Dấu hiệu"],
];

export function accounts(view) {
  return view.scope_accounts?.length ? view.scope_accounts : [view.alert.root_account_id];
}

export function evidenceButtons(ids, selected) {
  return ids.map(id => html`<button type="button" data-evidence="${id}"
    aria-controls="evidence-details" aria-pressed="${id === selected}">${id}</button>`);
}

export function evidenceDetail(view, summary, selected) {
  const current = view.evidence.find(item => item.id === selected);
  const item = current ?? summary.evidence.find(event => event.id === selected);
  return item ? html`<dl class="evidence">
    <dt>${item.label} · ${item.id}</dt><dd>${item.entity_ids.join(" → ")}</dd>
    <dd><time datetime="${item.ts}">${moment(item.ts)} GMT+7</time></dd>
    ${item.amount_vnd != null ? html`<dd class="num">${money(item.amount_vnd)}</dd>` : ""}
    ${item.kind === "ip_event" ? html`<dd>Ngữ cảnh mạng · 0 điểm</dd>` : ""}
    ${current ? "" : html`<dd>Bằng chứng từ bản tóm tắt hồ sơ</dd>`}</dl>`
    : html`<p class="muted">${view.evidence.length ? "Chọn mã để xem sự kiện gốc." : "Chưa có sự kiện trong kết quả."}</p>`;
}

export function branchButtons(view, pathIndex, selected) {
  const path = view.trace_paths?.[pathIndex];
  return path ? html`<div class="id-buttons" role="group" aria-label="Giao dịch theo thứ tự trong nhánh">
    ${evidenceButtons(path, selected)}</div>` : html``;
}

const option = (value, label, selected) => html`<option value="${value}" ${value === selected ? "selected" : ""}>${label}</option>`;

function branches(view, pathIndex) {
  if (!view.trace_paths?.length) return "";
  const edges = new Map(view.graph.edges.flatMap(edge => edge.evidence_ids.map(id => [id, edge])));
  return html`<div class="field branch-field"><label for="trace-path">Nhánh dòng tiền</label>
    <select id="trace-path">
      ${option("", `Tất cả nhánh (${view.trace_paths.length})`, pathIndex ?? "")}
      ${view.trace_paths.map((path, index) => {
        const nodes = [edges.get(path[0])?.source, ...path.map(id => edges.get(id)?.target)];
        const label = nodes.every(Boolean) ? `${nodes.join(" → ")} (${path.join(" → ")})` : path.join(" → ");
        return option(index, label, pathIndex);
      })}
    </select></div><div id="branch-ids"></div>`;
}

function caseExplanation(summary, selected) {
  const available = new Set(summary.evidence.map(item => item.id));
  const rows = explanations[summary.alert.id]?.filter(row => row.evidenceIds.every(id => available.has(id)));
  return rows?.length ? html`
    <section class="explanation" aria-labelledby="case-explanation-title">
      <h2 id="case-explanation-title" tabindex="-1">Giải trình hồ sơ ${summary.alert.id}</h2>
      <p class="muted">Dựa trên phạm vi tóm tắt mặc định của hồ sơ.</p>
      ${rows.map(row => html`<div class="finding">
        <h3>${row.title}</h3><p>${row.text}</p>
        <div class="id-buttons" role="group" aria-label="${row.title}">${evidenceButtons(row.evidenceIds, selected)}</div>
      </div>`)}
    </section>` : "";
}

const prompts = [
  ["Thiết bị chung", "Những tài khoản nào trong hồ sơ này dùng chung thiết bị trong 24 giờ qua?"],
  ["Vòng chuyển tiền", "Hồ sơ này có vòng chuyển tiền nào trong 24 giờ qua?"],
  ["Tóm tắt và bằng chứng", "Tóm tắt hồ sơ này và cho tôi xem những giao dịch làm bằng chứng"],
];

export function detail({ workspace, view, summary, plan, source, params, selected, pathIndex, question, panel, dock, graphExpanded, graphLayout, submittedQuestion, assistantOpen }) {
  const alert = view.alert;
  const graph = view.graph;
  return html`
    <a class="back-link" href="#" data-action="back">← Tổng quan vận hành</a>
    <header class="screen-head case-head">
      <div><p class="case-ref"><code>${alert.id}</code> ${badge(alert.severity)}</p>
        <h1 tabindex="-1">${alert.title}</h1></div>
      <div class="case-actions">
        <div><span class="muted">Điểm ưu tiên xác minh</span><strong class="score num">${alert.score}/100</strong>
          ${alert.id === "C04" && alert.score === 0 ? html`<button data-action="explain">Vì sao 0 điểm?</button>` : ""}
          ${alert.id === "A01" ? html`<button data-action="explain">Vì sao loại T104?</button>` : ""}
        </div>
        <button class="primary" data-action="report">Tạo bản nháp SAR</button>
      </div>
    </header>
    <div class="mobile-panels" role="group" aria-label="Vùng điều tra">
      ${mobilePanels.map(([key, label]) => html`<button data-panel="${key}" aria-pressed="${key === panel}"
        aria-controls="case-${key}">${label}</button>`)}
    </div>
    <div class="investigation-grid" data-mobile-panel="${panel}" data-assistant-open="${assistantOpen}">
      <div id="case-flow" class="flow-column">
        <section class="surface flow-panel" aria-labelledby="flow-title">
          <div class="flow-head">
            <div class="graph-heading"><h2 id="flow-title">Đồ thị dòng tiền</h2>
              <div class="layout-switch" role="group" aria-label="Bố cục đồ thị">
                <button data-layout="flow" aria-pressed="${graphLayout === "flow"}">Theo luồng</button>
                <button data-layout="relations" aria-pressed="${graphLayout === "relations"}">Theo quan hệ</button>
              </div>
              <button data-action="expand-graph" aria-expanded="${graphExpanded}" aria-controls="graph-stage">
                ${graphExpanded ? "Thu gọn đồ thị" : "Mở rộng đồ thị"}</button>
            </div>
            <div class="field-grid">
              <div class="field"><label for="param-root">Tài khoản gốc</label><select id="param-root">
                ${accounts(view).map(id => option(id, id === alert.root_account_id ? `${id} (gốc)` : id, params.root))}
              </select></div>
              <div class="field"><label for="param-window">Cửa sổ</label><select id="param-window">
                ${[1, 6, 24, 72].map(hours => option(hours, `${hours} giờ`, params.hours))}
              </select></div>
              <div class="field"><label for="param-hops">Số chặng</label><select id="param-hops">
                ${[1, 2, 3].map(hops => option(hops, `${hops} chặng`, params.hops))}
              </select></div>
            </div>
            <div class="quick-tools">${Object.entries(intents).map(([intent, label]) => html`
              <button data-intent="${intent}">${label}</button>`)}</div>
          </div>
          <div class="graph-frame ${graphExpanded ? "graph-expanded" : ""}" id="graph-stage">
            <div class="graph-canvas" tabindex="-1" role="img" aria-label="Sơ đồ dòng tiền và các liên kết theo hồ sơ"></div>
            <p id="graph-status" class="graph-status" role="status">${graph.nodes.length ? "Đang tải đồ thị…" : "Chưa có thực thể trong phạm vi này."}</p>
            ${graph.nodes.length ? html`<div class="graph-tools">
              <button data-action="zoom-in" aria-label="Phóng to">+</button>
              <button data-action="zoom-out" aria-label="Thu nhỏ">−</button>
              <button data-action="fit">Vừa khung</button></div>` : ""}
          </div>
          <div class="flow-foot">
            <div class="graph-legend" aria-label="Chú giải đồ thị">
              <span><i class="legend-account" aria-hidden="true"></i>Tài khoản</span>
              <span><i class="legend-device" aria-hidden="true"></i>Thiết bị</span>
              <span><i class="legend-ip" aria-hidden="true"></i>Địa chỉ IP</span>
              <span class="muted graph-count">${graph.nodes.length} thực thể · ${graph.edges.length} liên kết</span>
            </div>
            <p id="graph-selection" class="graph-selection" role="status" hidden></p>
            ${graph.truncated ? html`<p>Đã giới hạn phạm vi kết quả.</p>` : ""}
            ${branches(view, pathIndex)}
          </div>
        </section>
        <section class="surface case-dock" aria-label="Kiểm chứng hồ sơ">
          <div class="dock-bar">
            ${segments(dockPanels, dock, "dock", "Nội dung kiểm chứng")}
          </div>
          <div class="dock-content" id="dock-timeline" ${dock === "timeline" ? "" : "hidden"}>
            <h2>Trình tự giao dịch</h2>${transactionList(view)}
          </div>
          <div class="dock-content" id="dock-explain" ${dock === "explain" ? "" : "hidden"}>
            <h2>Lời trình báo</h2><p>${view.reported_context}</p>
            ${caseExplanation(summary, selected)}
          </div>
          <div class="dock-content findings" id="dock-findings" ${dock === "findings" ? "" : "hidden"}>
            <h2 tabindex="-1">Dấu hiệu trong ${plan?.window_hours ?? 24} giờ</h2>
            ${view.findings.length ? view.findings.map(item => html`<div class="finding">
              <p>${item.text} <strong class="points ${item.points > 0 ? "points-pos" : ""}">${item.points > 0 ? "+" : ""}${item.points} điểm</strong></p>
              <div class="id-buttons">${evidenceButtons(item.evidence_ids, selected)}</div></div>`)
              : html`<p class="muted">Chưa tìm thấy dấu hiệu phù hợp.</p>`}
          </div>
        </section>
      </div>
      <aside id="case-assistant" class="surface assistant ux u417" aria-label="Trợ lý điều tra">
        <button class="assistant-toggle assistant-reopen" type="button" data-action="toggle-assistant"
          aria-expanded="${assistantOpen}" aria-controls="assistant-content" aria-label="Mở trợ lý" title="Mở trợ lý"
          ${assistantOpen ? "hidden" : ""}>${assistantPanelIcon()}<span>Trợ lý điều tra</span></button>
        <div id="assistant-content" ${assistantOpen ? "" : "hidden"}>
        <div class="assistant-head">
          <span class="assistant-mark" aria-hidden="true">✧</span>
          <div><h2 id="assistant-title">Trợ lý điều tra</h2>
            <p class="muted">${workspace.ai_mode === "live" ? "AI trực tuyến" : "Chế độ mẫu"}</p></div>
          <button class="assistant-toggle assistant-close u417-tg" type="button" data-action="toggle-assistant"
            aria-expanded="${assistantOpen}" aria-controls="assistant-content" aria-label="Thu gọn trợ lý" title="Thu gọn trợ lý">
            ${assistantPanelIcon()}</button>
        </div>
        <div class="assistant-context">Hồ sơ <code>${alert.id}</code> · Gốc <code>${alert.root_account_id}</code></div>
        ${plan ? html`<div class="assistant-result">
          ${submittedQuestion ? html`<p class="question-message">${submittedQuestion}</p>` : ""}
          <div class="result-message">
            <strong>${intents[plan.intent]}</strong>
            <p class="plan-status" role="status">${sources[source]} · ${plan.root_account_id} · ${plan.window_hours} giờ · ${plan.max_hops} chặng</p>
            ${answerEvidence(view, selected)}
            ${view.findings.length ? html`<button data-dock="findings">Xem dấu hiệu</button>` : ""}
          </div>
        </div>` : ""}
        <form id="ask-form">
          <div class="prompt-buttons">
            <button type="button" data-prompt="Truy vết tiền từ ${alert.root_account_id} trong 24 giờ qua và xem bên nhận có chung thiết bị không">Dùng câu hỏi gợi ý</button>
            ${prompts.map(([label, text]) => html`<button type="button" data-prompt="${text}">Hỏi: ${label}</button>`)}
          </div>
          ${composer(question)}
        </form>
        </div>
      </aside>
      <section id="case-evidence" class="surface evidence-panel" aria-labelledby="evidence-title">
        <h2 id="evidence-title">Kiểm tra bằng chứng</h2>
        <div class="ids id-buttons" aria-label="Mã bằng chứng trong kết quả">${evidenceButtons(view.evidence.map(item => item.id), selected)}</div>
        <div id="evidence-details" tabindex="-1" role="region" aria-label="Chi tiết bằng chứng"></div>
        <button id="show-evidence-graph" data-action="show-evidence-graph" hidden>Xem trên đồ thị</button>
        <button id="return-evidence" data-action="return-evidence" hidden>Quay về vị trí đã chọn</button>
      </section>
    </div>
    <div id="sar"></div>`;
}

function answerEvidence(view, selected) {
  const available = new Set(view.evidence.map(item => item.id));
  const rows = [
    ...(view.trace_paths ?? []).map(ids => ({ label: "Nhánh dòng tiền", ids })),
    ...view.findings.map(item => ({ label: item.text, ids: item.evidence_ids })),
  ];
  if (!rows.length && available.size) rows.push({ label: "Bằng chứng trong phạm vi", ids: [...available] });
  return html`
    ${view.findings.length ? "" : html`<p>Chưa tìm thấy dấu hiệu phù hợp.</p>`}
    <section class="answer-evidence" aria-label="Bằng chứng trong câu trả lời">
      ${rows.map(({ label, ids }) => html`<div class="answer-evidence-row">
        <p>${label}</p>
        <div class="id-buttons">${evidenceButtons([...new Set(ids)].filter(id => available.has(id)), selected)}</div>
      </div>`)}
    </section>`;
}

function assistantPanelIcon() {
  return html`<svg viewBox="0 0 18 18" aria-hidden="true"><rect x="2" y="3" width="14" height="12" rx="2"></rect>
    <path d="M11 3v12M6 6.5l2.5 2.5L6 11.5"></path></svg>`;
}

function transactionList(view) {
  const transactions = view.evidence.filter(item => item.kind === "transaction")
    .sort((a, b) => Date.parse(a.ts) - Date.parse(b.ts));
  return transactions.length ? html`<ul class="transactions">${transactions.map(item => html`<li>
    <button data-evidence="${item.id}" aria-controls="evidence-details" aria-pressed="false">
      <strong><code>${item.id}</code> · ${item.entity_ids.join(" → ")}</strong>
      <span class="muted">${moment(item.ts)} GMT+7</span><span class="num">${item.amount_vnd == null ? "—" : money(item.amount_vnd)}</span>
    </button></li>`)}</ul>` : html`<p class="muted">Chưa có giao dịch trong phạm vi này.</p>`;
}
