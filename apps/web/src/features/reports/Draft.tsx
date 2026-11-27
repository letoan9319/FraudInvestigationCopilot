import type { Report } from "../../api/client";

export function Draft({ report, onClose }: { report: Report; onClose: () => void }) {
  function download() {
    const url = URL.createObjectURL(new Blob([report.markdown], { type: "text/markdown;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url; link.download = report.filename; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return <section className="report panel" aria-label="Bản nháp SAR">
    <header className="panel-head"><h2>Bản nháp SAR</h2><div className="actions">
      <button onClick={download}>Tải Markdown</button><button onClick={() => window.print()}>In / Lưu PDF</button>
      <button onClick={onClose}>Đóng bản nháp</button></div></header>
    <pre>{report.markdown}</pre>
  </section>;
}
