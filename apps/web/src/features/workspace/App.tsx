import { useEffect, useRef, useState } from "react";
import { api, ApiError, type CaseView, type Plan, type Report, type Workspace } from "../../api/client";
import { FlowGraph } from "../graph/FlowGraph";
import { Draft } from "../reports/Draft";
import preview from "../../../../../packages/contracts/fixtures/a01.json";

const example = preview as CaseView;
const tools: [Plan["intent"], string][] = [
  ["trace_flow", "Truy vết dòng tiền"], ["shared_device", "Thiết bị chung"],
  ["cycle", "Vòng chuyển tiền"], ["case_summary", "Tóm tắt hồ sơ"],
];
const severity = { LOW: "Thấp", MEDIUM: "Trung bình", HIGH: "Cao" };
const moment = (s: string) => new Intl.DateTimeFormat("vi-VN", { timeZone: "Asia/Ho_Chi_Minh",
  day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(s));
const money = (n: number) => new Intl.NumberFormat("vi-VN").format(n) + " VND";

function Topbar() {
  return <header className="topbar"><strong>Fraud Investigation <em>Copilot</em></strong>
    <span>Dữ liệu giả lập</span></header>;
}

export function App() {
  const [workspace, setWorkspace] = useState<Workspace>();
  const [view, setView] = useState<CaseView>();
  const [plan, setPlan] = useState<Plan>();
  const [source, setSource] = useState("");
  const [selected, setSelected] = useState<string>();
  const [question, setQuestion] = useState("");
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const [pollKey, setPollKey] = useState(0);
  const [paused, setPaused] = useState(false);
  const phase = workspace?.phase;
  const runId = workspace?.run_id;
  const cid = view?.alert.id;
  const rev = workspace?.snapshot_revision;
  const evidence = view?.evidence.find(e => e.id === selected);

  function showCase(next: CaseView) {
    setView(next); setPlan(undefined); setSelected(undefined); setReport(undefined);
    setSource(""); setQuestion("");
  }

  async function open(w: Workspace, id = w.default_alert_id) {
    const next = await api.view(id, w.snapshot_revision);
    setWorkspace(w); showCase(next); setPaused(false);
  }

  async function act(task: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true; setBusy(true); setError("");
    try { await task(); }
    catch (e) {
      setError(e instanceof Error ? e.message : "Kết nối gián đoạn.");
      if (e instanceof ApiError && e.status === 401) { setWorkspace(undefined); setView(undefined); }
      if (e instanceof ApiError && e.status === 409) {
        try { await open(await api.workspace()); } catch { setView(undefined); setWorkspace(undefined); }
      }
    } finally { lock.current = false; setBusy(false); }
  }

  useEffect(() => {
    if (phase !== "running") return;
    const controller = new AbortController();
    const deadline = Date.now() + 8000;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await api.workspace(controller.signal);
        if (controller.signal.aborted) return;
        if (next.phase === "complete" || next.phase === "idle") {
          const id = next.alerts.find(a => a.origin === "simulator")?.id ?? next.default_alert_id;
          const result = await api.view(id, next.snapshot_revision, controller.signal);
          if (!controller.signal.aborted) { showCase(result); setWorkspace(next); }
          return;
        }
        setWorkspace(old => old?.snapshot_revision === next.snapshot_revision ? old : next);
        if (Date.now() >= deadline) { setPaused(true); return; }
        timer = setTimeout(poll, 750);
      } catch (e) {
        if (!controller.signal.aborted) {
          setError(e instanceof Error ? e.message : "Mất kết nối."); setPaused(true);
          if (e instanceof ApiError && e.status === 401) { setWorkspace(undefined); setView(undefined); }
        }
      }
    }
    timer = setTimeout(poll, 750);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [phase, runId, pollKey]);

  async function ask(intent?: Plan["intent"]) {
    if (!view || !cid || !rev) return;
    const ref = { alert_id: cid, snapshot_revision: rev };
    const result = intent ? await api.investigate({ ...ref, quick_plan: {
      intent, root_account_id: view.alert.root_account_id, window_hours: 24,
      max_hops: 3, include_shared_devices: intent === "trace_flow",
    } }) : await api.investigate({ ...ref, prompt: question });
    setView(result.result); setPlan(result.plan); setSelected(undefined); setReport(undefined);
    setSource(result.plan_source === "quick_action" ? "Thao tác trực tiếp" : "Câu hỏi mẫu");
  }

  const running = phase === "running";
  const disabled = busy || running;
  if (!workspace || !view) return <><Topbar/><main className="welcome">
    <section className="intro"><p className="eyebrow">Bàn làm việc của Fraud Analyst</p>
      <h1>Điều tra<br/><i>dòng tiền.</i></h1>
      <p className="lead">Truy vết giao dịch, đối chiếu thiết bị và lập báo cáo từ bằng chứng trong từng hồ sơ.</p>
      <button className="primary" disabled={busy} onClick={() => act(async () => open(await api.enter()))}>
        {busy ? "Đang mở phiên…" : "Vào bản demo"}</button>{error && <p role="alert">{error}</p>}
    </section>
    <section className="panel preview"><div className="panel-head"><div><p className="eyebrow">Xem trước hồ sơ A01</p>
      <h2>{example.alert.title}</h2></div><code>{example.alert.root_account_id}</code></div>
      <FlowGraph graph={example.graph} root={example.alert.root_account_id}/>
      <p className="legend">Tài khoản gốc V001 · Thiết bị dùng chung D007</p></section>
  </main></>;

  const graph = running && workspace.simulation_preview ? workspace.simulation_preview : view.graph;
  const root = running && workspace.simulation_preview ? graph.nodes[0].id : view.alert.root_account_id;
  return <><Topbar/><main className="desk">
    <header className="desk-title"><div><p className="eyebrow">Không gian điều tra</p><h1>Sổ hồ sơ</h1></div>
      <div className="actions"><button disabled={disabled || phase === "complete"}
        onClick={() => act(async () => { setWorkspace(await api.start()); setReport(undefined); setSelected(undefined); })}>
        {running ? "Đang mô phỏng…" : "Chạy mô phỏng"}</button>
        <button disabled={busy || (running && !paused)} onClick={() => act(async () => open(await api.reset()))}>Đặt lại demo</button></div></header>
    {error && <p className="notice" role="alert">{error}</p>}
    {paused && running && <button onClick={() => { setPaused(false); setError(""); setPollKey(n => n + 1); }}>Tiếp tục tải mô phỏng</button>}
    <div className="columns"><aside className="panel inbox"><div className="panel-head"><h2>Cảnh báo</h2><b>{workspace.alerts.length}</b></div>
      {workspace.alerts.map(a => <button key={a.id} className={a.id === cid ? "case active" : "case"} disabled={disabled}
        aria-pressed={a.id === cid} onClick={() => act(async () => open(workspace, a.id))}>
        <span className="case-meta"><code>{a.origin === "simulator" ? "LIVE" : a.id}</code><span>{severity[a.severity]}</span></span>
        <strong>{a.title}</strong></button>)}</aside>
      <div className="center"><section className="panel"><div className="panel-head"><div><p className="eyebrow">
        {running ? "Mô phỏng trực tiếp" : "Hồ sơ " + view.alert.id}</p><h2>{running ? "Sự kiện đang về" : view.alert.title}</h2></div>
        {!running && <span className="score"><b>{view.alert.score}</b> / 100</span>}</div>
        <FlowGraph graph={graph} root={root} selected={selected} onSelect={running ? undefined : setSelected}/>
        <div className="legend">{graph.nodes.length} thực thể · {graph.edges.length} liên kết · Mũi tên chỉ chiều sự kiện</div>
        {graph.truncated && <p className="notice">Đã giới hạn phạm vi kết quả.</p>}</section>
        <section className="panel facts"><p className="eyebrow">Lời trình báo</p><p>{view.reported_context}</p>
          <h3>Dấu hiệu trong {plan?.window_hours ?? 24} giờ</h3>
          {view.findings.length === 0 && <p>Chưa tìm thấy dấu hiệu phù hợp.</p>}
          {view.findings.map(f => <div className="finding" key={f.rule}><span>{f.text}</span>
            <div>{f.evidence_ids.map(id => <button disabled={disabled} key={id} onClick={() => setSelected(id)}>{id}</button>)}</div></div>)}
        </section></div>
      <aside className="side"><section className="panel controls"><p className="eyebrow">Chế độ mẫu</p><h2>Trợ lý điều tra</h2>
        <label htmlFor="question">Câu hỏi tiếng Việt</label><textarea id="question" maxLength={500} value={question}
          onChange={e => setQuestion(e.target.value)} placeholder="Chọn câu gợi ý để bắt đầu" />
        <button className="text-button" disabled={disabled} onClick={() => setQuestion(
          `Truy vết tiền từ ${view.alert.root_account_id} trong 24 giờ qua và xem bên nhận có chung thiết bị không`)}>Dùng câu hỏi gợi ý</button>
        <button className="primary" disabled={disabled || !question.trim()} onClick={() => act(() => ask())}>Phân tích</button>
        <div className="tool-list">{tools.map(([intent, label]) => <button key={intent} disabled={disabled}
          onClick={() => act(() => ask(intent))}>{label}</button>)}</div>
        {source && <small role="status">{source} · {plan?.window_hours} giờ</small>}
      </section><section className="panel controls"><h2>Bằng chứng</h2>
        <div className="ids">{view.evidence.map(e => <button key={e.id} aria-pressed={selected === e.id} disabled={disabled}
          onClick={() => setSelected(e.id)}>{e.id}</button>)}</div>
        {evidence ? <dl className="evidence"><dt>{evidence.label} · {evidence.id}</dt>
          <dd>{evidence.entity_ids.join(" → ")}</dd><dd>{moment(evidence.ts)} GMT+7</dd>
          {evidence.amount_vnd && <dd>{money(evidence.amount_vnd)}</dd>}
          {evidence.kind === "ip_event" && <dd>Ngữ cảnh mạng · 0 điểm</dd>}</dl> :
          <small>{view.evidence.length ? "Chọn mã để xem sự kiện gốc." : "Chưa có sự kiện trong kết quả."}</small>}
        <button className="report-button" disabled={disabled} onClick={() => act(async () => {
          const draft = await api.report({ alert_id: view.alert.id, snapshot_revision: view.snapshot_revision, plan });
          setReport(draft); requestAnimationFrame(() => document.querySelector(".report")?.scrollIntoView({ behavior: "smooth" }));
        })}>Tạo bản nháp SAR</button></section></aside>
    </div>{report && <Draft report={report} onClose={() => setReport(undefined)}/>}
  </main></>;
}
