import { useState } from "react";
import type { CaseView, Plan, Report } from "../../api/client";

const severityLabels = { LOW: "Thấp", MEDIUM: "Trung bình", HIGH: "Cao" } as const;
const intentLabels: Record<Plan["intent"], string> = {
  trace_flow: "Truy vết dòng tiền",
  shared_device: "Thiết bị dùng chung",
  cycle: "Vòng chuyển tiền",
  case_summary: "Tóm tắt toàn hồ sơ",
};
const originLabels = {
  seed: "Hồ sơ mẫu",
  simulator: "Mô phỏng trực tiếp (LIVE)",
  control: "Hồ sơ đối chứng",
} as const;

const fullMoment = (s: string) =>
  new Intl.DateTimeFormat("vi-VN", {
    timeZone: "Asia/Ho_Chi_Minh",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(s));

const money = (n: number) => new Intl.NumberFormat("vi-VN").format(n) + " VND";

export function Draft({
  report,
  view,
  plan,
  onClose,
}: {
  report: Report;
  view?: CaseView;
  plan?: Plan;
  onClose: () => void;
}) {
  const [showRaw, setShowRaw] = useState(false);

  function download() {
    const url = URL.createObjectURL(new Blob([report.markdown], { type: "text/markdown;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = report.filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const effectivePlan: Plan | undefined = view
    ? plan ?? {
        intent: "case_summary",
        root_account_id: view.alert.root_account_id,
        window_hours: 24,
        max_hops: 3,
        include_shared_devices: false,
      }
    : undefined;

  return (
    <section className="report panel" aria-label="Bản nháp SAR">
      <header className="panel-head">
        <div>
          <p className="eyebrow">Xuất báo cáo</p>
          <h2>Bản nháp SAR</h2>
        </div>
        <div className="actions">
          {view && (
            <button type="button" onClick={() => setShowRaw(v => !v)}>
              {showRaw ? "Xem bản trình bày" : "Xem Markdown gốc"}
            </button>
          )}
          <button type="button" onClick={download}>Tải Markdown</button>
          <button type="button" onClick={() => window.print()}>In / Lưu PDF</button>
          <button type="button" onClick={onClose}>Đóng bản nháp</button>
        </div>
      </header>

      {showRaw || !view || !effectivePlan ? (
        <pre className="report-md">{report.markdown}</pre>
      ) : (
        <article className="report-sheet">
          <div className="sar-banner">
            Bản nháp nội bộ · Dữ liệu giả lập · Chờ chuyên viên duyệt
          </div>

          <header className="sar-header">
            <p className="sar-kicker">Báo cáo giao dịch đáng ngờ (SAR)</p>
            <h3>{report.title}</h3>
            <p className="sar-subtitle">{view.alert.title}</p>
            <p className="sar-context">{view.reported_context}</p>
          </header>

          <dl className="sar-meta-grid">
            <div>
              <dt>Mã hồ sơ</dt>
              <dd>
                <code>{view.alert.id}</code> · {originLabels[view.alert.origin]}
              </dd>
            </div>
            <div>
              <dt>Điểm ưu tiên &amp; mức độ</dt>
              <dd className="sar-score-row">
                <strong className="num">{view.alert.score}/100</strong>
                <span className={`sev sev-${view.alert.severity}`}>
                  {severityLabels[view.alert.severity]}
                </span>
              </dd>
            </div>
            <div>
              <dt>Phạm vi truy vấn</dt>
              <dd>
                {intentLabels[effectivePlan.intent]} · gốc <code>{effectivePlan.root_account_id}</code> ·{" "}
                <span className="num">{effectivePlan.window_hours} giờ</span> · tối đa{" "}
                <span className="num">{effectivePlan.max_hops} hop</span>
              </dd>
            </div>
            <div>
              <dt>Mốc phân tích</dt>
              <dd className="num">{fullMoment(view.alert.as_of)} GMT+7</dd>
            </div>
            <div>
              <dt>Phiên bản dữ liệu (Revision)</dt>
              <dd><code>{report.snapshot_revision}</code></dd>
            </div>
            <div>
              <dt>Bộ phát hiện</dt>
              <dd>rules-v1 · Tạo từ bằng chứng đã truy vấn</dd>
            </div>
          </dl>

          <section className="sar-section">
            <h4>1. Dấu hiệu phát hiện trong phạm vi</h4>
            {view.findings.length === 0 ? (
              <p className="sar-empty">Chưa thấy dấu hiệu phù hợp trong phạm vi đã chọn.</p>
            ) : (
              <ul className="sar-findings">
                {view.findings.map(f => (
                  <li key={f.rule} className="sar-finding">
                    <div className="sar-finding-main">
                      <span>{f.text}</span>
                      <span className={f.points > 0 ? "points points-pos" : "points"}>
                        {f.points > 0 ? `+${f.points} điểm` : "0 điểm"}
                      </span>
                    </div>
                    <div className="sar-finding-ids">
                      {f.evidence_ids.map(id => (
                        <code key={id}>{id}</code>
                      ))}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="sar-section">
            <h4>2. Bảng trình tự sự kiện</h4>
            <div className="sar-table-wrap">
              <table className="sar-table">
                <thead>
                  <tr>
                    <th>Thời gian GMT+7</th>
                    <th>Mã</th>
                    <th>Loại</th>
                    <th>Luồng thực thể</th>
                    <th className="num-col">Số tiền / Ghi chú</th>
                  </tr>
                </thead>
                <tbody>
                  {view.evidence.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="sar-empty">
                        Chưa có sự kiện nào trong phạm vi đã chọn.
                      </td>
                    </tr>
                  ) : (
                    view.evidence.map(e => (
                      <tr key={e.id}>
                        <td className="num">{fullMoment(e.ts)}</td>
                        <td><code>{e.id}</code></td>
                        <td>{e.label}</td>
                        <td><code>{e.entity_ids.join(" → ")}</code></td>
                        <td className="num-col num">
                          {e.amount_vnd != null
                            ? money(e.amount_vnd)
                            : e.kind === "ip_event"
                              ? "Ngữ cảnh mạng · 0 điểm"
                              : "—"}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
            {view.graph.truncated && (
              <p className="sar-note">Đã giới hạn phạm vi kết quả.</p>
            )}
          </section>

          <section className="sar-section sar-verify">
            <h4>3. Việc cần xác minh</h4>
            <ul>
              <li>Đối chiếu giao dịch gốc và lời trình báo.</li>
              <li>Xác minh người sử dụng thiết bị trước khi bàn giao nhận định.</li>
            </ul>
            <div className="sar-signoff">
              <div>
                <span>Chuyên viên lập báo cáo</span>
                <strong>Chờ ký duyệt nội bộ</strong>
              </div>
              <div>
                <span>Quản lý phê duyệt</span>
                <strong>Chờ xác nhận</strong>
              </div>
            </div>
          </section>
        </article>
      )}
    </section>
  );
}
