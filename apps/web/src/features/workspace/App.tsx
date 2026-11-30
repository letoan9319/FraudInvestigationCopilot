import { ChatComposer } from "./ChatComposer";
import { ThinkingStatus } from "./ThinkingStatus";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, type CaseView, type Explanation, type Investigation, type Plan, type Report, type Workspace } from "../../api/client";
import { displayId } from "../../displayId";
import { InvestigationAnswer } from "./InvestigationAnswer";
import { FlowGraph } from "../graph/FlowGraph";
import { Draft } from "../reports/Draft";
import preview from "../../../../../packages/contracts/fixtures/a01.json";

const example = preview as CaseView;
const tools: [Plan["intent"], string][] = [
  ["trace_flow", "Truy vết dòng tiền"],
  ["shared_device", "Thiết bị chung"],
  ["cycle", "Vòng chuyển tiền"],
  ["case_summary", "Tóm tắt hồ sơ"],
];
const extraTemplates: [string, string][] = [
  ["Thiết bị chung", "Những tài khoản nào trong hồ sơ này dùng chung thiết bị trong 24 giờ qua?"],
  ["Vòng chuyển tiền", "Hồ sơ này có vòng chuyển tiền nào trong 24 giờ qua?"],
  ["Tóm tắt và bằng chứng", "Tóm tắt hồ sơ này và cho tôi xem những giao dịch làm bằng chứng"],
];
const windowOptions: Plan["window_hours"][] = [1, 6, 24, 72];
const hopOptions = [1, 2, 3] as const;
const severity = { LOW: "Thấp", MEDIUM: "Trung bình", HIGH: "Cao" } as const;
const moment = (s: string) =>
  new Intl.DateTimeFormat("vi-VN", {
    timeZone: "Asia/Ho_Chi_Minh",
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(s));
const money = (n: number) => new Intl.NumberFormat("vi-VN").format(n) + " VND";

type Turn = {
  question: string;
  result?: Investigation;
  explanation?: Explanation;
  explanationError?: string;
  explaining?: boolean;
  elapsedMs?: number;
  explanationElapsedMs?: number;
  error?: string;
};

type DraftSnapshot = { report: Report; view: CaseView; plan?: Plan };

function Topbar() {
  return (
    <header className="topbar">
      <strong>Fraud Investigation <em>Copilot</em></strong>
      <span>Dữ liệu giả lập</span>
    </header>
  );
}

export function App() {
  const [workspace, setWorkspace] = useState<Workspace>();
  const [view, setView] = useState<CaseView>();
  const [restoring, setRestoring] = useState(true);
  const [inboxTab, setInboxTab] = useState<"alerts" | "controls">("alerts");
  const [rankMode, setRankMode] = useState<"rules" | "gnn">("rules");
  const [plan, setPlan] = useState<Plan>();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [activeTurn, setActiveTurn] = useState<number>();
  const [showDetails, setShowDetails] = useState(false);
  const [showCases, setShowCases] = useState(false);
  const [selected, setSelected] = useState<string>();
  const [tracePathIndex, setTracePathIndex] = useState<number>();
  const [question, setQuestion] = useState("");
  const [rootAccount, setRootAccount] = useState("");
  const [windowHours, setWindowHours] = useState<Plan["window_hours"]>(24);
  const [maxHops, setMaxHops] = useState<number>(3);
  const [draft, setDraft] = useState<DraftSnapshot>();
  const [error, setError] = useState("");
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const chatRequest = useRef<AbortController | null>(null);
  const [chatPending, setChatPending] = useState(false);
  const promptRef = useRef<HTMLTextAreaElement>(null);
  const threadRef = useRef<HTMLDivElement>(null);
  const [pollKey, setPollKey] = useState(0);
  const [paused, setPaused] = useState(false);

  const phase = workspace?.phase;
  const runId = workspace?.run_id;
  const cid = view?.alert.id;
  const rev = workspace?.snapshot_revision;
  const evidence = view?.evidence.find(e => e.id === selected);

  useEffect(() => {
    const thread = threadRef.current;
    if (thread) thread.scrollTop = thread.scrollHeight;
  }, [turns.length, activeTurn, suggestions]);

  function showCase(next: CaseView) {
    setView(next);
    setPlan(undefined);
    setSelected(undefined);
    setTracePathIndex(undefined);
    setDraft(undefined);
    setTurns([]);
    setActiveTurn(undefined);
    setShowDetails(next.alert.origin === "simulator");
    setShowCases(false);
    setQuestion("");
    setRootAccount(next.alert.root_account_id);
    setWindowHours(24);
    setMaxHops(3);
    setSuggestions([]);
  }

  async function open(w: Workspace, id = w.default_alert_id) {
    const next = await api.view(id, w.snapshot_revision);
    setWorkspace(w);
    showCase(next);
    setPaused(false);
  }

  useEffect(() => {
    const controller = new AbortController();
    (async () => {
      try {
        const w = await api.workspace(controller.signal);
        if (controller.signal.aborted) return;
        const targetId =
          w.phase === "complete"
            ? w.alerts.find(a => a.origin === "simulator")?.id ?? w.default_alert_id
            : w.default_alert_id;
        const next = await api.view(targetId, w.snapshot_revision, controller.signal);
        if (controller.signal.aborted) return;
        setWorkspace(w);
        showCase(next);
      } catch {
        // Silent 401/offline check: remain cleanly on Welcome screen without an error banner.
      } finally {
        if (!controller.signal.aborted) setRestoring(false);
      }
    })();
    return () => controller.abort();
  }, []);

  async function act(task: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    setSuggestions([]);
    try {
      await task();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Kết nối gián đoạn.");
      if (e instanceof ApiError) {
        setSuggestions(e.suggestions);
        if (e.status === 401) {
          setWorkspace(undefined);
          setView(undefined);
        }
        if (e.status === 409) {
          try {
            await open(await api.workspace());
          } catch {
            setView(undefined);
            setWorkspace(undefined);
          }
        }
      }
    } finally {
      lock.current = false;
      setBusy(false);
    }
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
          if (!controller.signal.aborted) {
            setInboxTab("alerts");
            showCase(result);
            setWorkspace(next);
          }
          return;
        }
        setWorkspace(old => (old?.snapshot_revision === next.snapshot_revision ? old : next));
        if (Date.now() >= deadline) {
          setPaused(true);
          return;
        }
        timer = setTimeout(poll, 750);
      } catch (e) {
        if (!controller.signal.aborted) {
          setError(e instanceof Error ? e.message : "Mất kết nối.");
          setPaused(true);
          if (e instanceof ApiError && e.status === 401) {
            setWorkspace(undefined);
            setView(undefined);
          }
        }
      }
    }
    timer = setTimeout(poll, 750);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [phase, runId, pollKey]);

  const scopeAccounts = view?.scope_accounts?.length
    ? view.scope_accounts
    : view
      ? [view.alert.root_account_id]
      : [];
  const effectiveRoot = scopeAccounts.includes(rootAccount)
    ? rootAccount
    : (view?.alert.root_account_id ?? "");

  function showResult(investigation: Investigation, index: number, showInspector: boolean) {
    const { result, plan } = investigation;
    setView(result);
    setPlan(plan);
    setRootAccount(plan.root_account_id);
    setWindowHours(plan.window_hours);
    setMaxHops(plan.max_hops);
    setSelected(undefined);
    setTracePathIndex(undefined);
    setDraft(undefined);
    setActiveTurn(index);
    setShowDetails(showInspector);
  }

  async function runChatRequest<T>(request: (signal: AbortSignal) => Promise<T>) {
    const controller = new AbortController();
    chatRequest.current = controller;
    setChatPending(true);
    try {
      const result = await request(controller.signal);
      controller.signal.throwIfAborted();
      return result;
    } finally {
      chatRequest.current = null;
      setChatPending(false);
    }
  }

  async function ask(intent?: Plan["intent"]) {
    if (!view || !cid || !rev) return;
    const prompt = question.trim();
    if (!intent && !prompt) return;
    const label = intent ? tools.find(([id]) => id === intent)?.[1] ?? intent : prompt;
    const index = turns.length;
    setTurns(previous => [...previous, { question: label }]);
    if (!intent) setQuestion("");

    const ref = { alert_id: cid, snapshot_revision: rev };
    const wholeCase = intent === "case_summary" || intent === "shared_device";
    const started = performance.now();
    try {
      const result = await runChatRequest(signal => intent
        ? api.investigate({
            ...ref,
            quick_plan: {
              intent,
              root_account_id: wholeCase ? view.alert.root_account_id : effectiveRoot,
              window_hours: windowHours,
              max_hops: maxHops,
              include_shared_devices: intent === "trace_flow",
            },
          }, signal)
        : api.investigate({ ...ref, prompt }, signal));
      const elapsedMs = performance.now() - started;
      setTurns(previous => previous.map((turn, i) => i === index ? { ...turn, result, elapsedMs } : turn));
      showResult(result, index, false);
    } catch (error) {
      const message = error instanceof DOMException && error.name === "AbortError"
        ? "Đã dừng chờ phân tích."
        : error instanceof Error ? error.message : "Kết nối gián đoạn.";
      setTurns(previous => previous.map((turn, i) => i === index ? { ...turn, error: message } : turn));
      if (error instanceof ApiError) {
        setSuggestions(error.suggestions);
        if (error.status === 401 || error.status === 409) throw error;
      }
    }
  }

  function openResult(result: Investigation, index: number, evidenceId?: string) {
    showResult(result, index, true);
    setSelected(evidenceId);
    requestAnimationFrame(() => {
      const target = document.getElementById(evidenceId ? "case-evidence" : "case-graph");
      target?.scrollIntoView({ block: "nearest" });
    });
  }

  async function explainTurn(investigation: Investigation, index: number) {
    const { result, plan } = investigation;
    const update = (patch: Partial<Turn>) =>
      setTurns(previous => previous.map((turn, i) => i === index ? { ...turn, ...patch } : turn));

    update({ explaining: true, explanationError: undefined });
    const started = performance.now();
    try {
      const explanation = await runChatRequest(signal => api.explain({
        alert_id: result.alert.id, snapshot_revision: result.snapshot_revision, plan,
      }, signal));
      update({ explanation, explanationElapsedMs: performance.now() - started });
    } catch (error) {
      const message = error instanceof DOMException && error.name === "AbortError"
        ? "Đã dừng chờ giải thích."
        : error instanceof Error ? error.message : "Giải thích sâu hiện chưa khả dụng.";
      update({ explanationError: message });
    } finally {
      update({ explaining: false });
    }
  }

  function pickSuggestion(text: string) {
    setQuestion(text);
    setError("");
    setSuggestions([]);
    promptRef.current?.focus();
  }

  const running = phase === "running";
  const disabled = busy || running;
  const showInspector = showDetails || running;

  if (restoring) {
    return (
      <>
        <Topbar />
        <main className="desk restoring" aria-busy="true">
          <p className="eyebrow">Đang khôi phục phiên làm việc…</p>
        </main>
      </>
    );
  }

  if (!workspace || !view) {
    return (
      <>
        <Topbar />
        <main className="welcome">
          <section className="intro">
            <p className="eyebrow">Bàn làm việc của Fraud Analyst</p>
            <h1>Điều tra<br /><i>dòng tiền.</i></h1>
            <p className="lead">
              Truy vết giao dịch, đối chiếu thiết bị và lập báo cáo từ bằng chứng trong từng hồ sơ.
            </p>
            <button
              type="button"
              className="primary"
              disabled={busy}
              onClick={() => act(async () => open(await api.enter()))}
            >
              {busy ? "Đang mở phiên…" : "Vào bản demo"}
            </button>
            {error && <p role="alert">{error}</p>}
          </section>
          <section className="panel preview">
            <div className="panel-head">
              <div>
                <p className="eyebrow">Xem trước hồ sơ A01</p>
                <h2>{example.alert.title}</h2>
              </div>
              <code>{example.alert.root_account_id}</code>
            </div>
            <FlowGraph graph={example.graph} root={example.alert.root_account_id} />
            <p className="legend">Tài khoản gốc V001 · Thiết bị dùng chung D007</p>
          </section>
        </main>
      </>
    );
  }

  const controls = workspace.controls ?? [];
  const activeTab = inboxTab === "controls" && controls.length > 0 ? "controls" : "alerts";
  const ranking = activeTab === "alerts" ? workspace.gnn_ranking : null;
  const gnnScores = rankMode === "gnn" ? ranking?.scores : undefined;
  const scopedRanking = ranking?.scope === "payroll_refund";
  const compareByTime = (a: Workspace["alerts"][number], b: typeof a) =>
    Date.parse(b.as_of) - Date.parse(a.as_of) || a.id.localeCompare(b.id);
  const ruleCases = ranking
    ? [...workspace.alerts].sort((a, b) => b.score - a.score || compareByTime(a, b))
    : workspace.alerts;
  const rankedCases = gnnScores
    ? ruleCases.filter(a => gnnScores[a.id] !== undefined)
        .sort((a, b) => gnnScores[b.id] - gnnScores[a.id] || compareByTime(a, b))
    : [];
  const caseGroups = activeTab === "controls" ? [{ label: "", cases: controls }]
    : scopedRanking && gnnScores ? [
        { label: "Ưu tiên LedgerSAGE", cases: rankedCases },
        { label: "Theo luật", cases: ruleCases.filter(a => gnnScores[a.id] === undefined) },
      ]
    : [{ label: "", cases: gnnScores ? rankedCases : ruleCases }];
  const graph = running && workspace.simulation_preview ? workspace.simulation_preview : view.graph;
  const tracePaths = running ? [] : (view.trace_paths ?? []);
  const tracePath = tracePathIndex === undefined ? undefined : tracePaths[tracePathIndex];
  const edgesById = new Map(graph.edges.map(edge => [edge.id, edge]));
  const root =
    running && workspace.simulation_preview
      ? (graph.nodes[0]?.id ?? view.alert.root_account_id)
      : view.alert.root_account_id;

  return (
    <>
      <Topbar />
      <main className="desk investigation-desk violet-workspace">
        <header className="desk-title">
          <h1>Sổ điều tra</h1>
          <div className="actions">
            <button
              type="button"
              className="primary"
              disabled={disabled || phase === "complete"}
              onClick={() =>
                act(async () => {
                  setInboxTab("alerts");
                  setWorkspace(await api.start());
                  setDraft(undefined);
                  setSelected(undefined);
                })
              }
            >
              {running ? "Đang mô phỏng…" : "Chạy mô phỏng"}
            </button>
            <button
              type="button"
              disabled={busy || (running && !paused)}
              onClick={() =>
                act(async () => {
                  setInboxTab("alerts");
                  await open(await api.reset());
                })
              }
            >
              Đặt lại demo
            </button>
          </div>
        </header>
        {error && (
          <div className="notice" role="alert">
            <p>{error}</p>
            {suggestions.length > 0 && (
              <div className="suggestion-list" aria-label="Gợi ý câu hỏi">
                {suggestions.map(item => (
                  <button
                    key={item}
                    type="button"
                    className="chip"
                    onClick={() => pickSuggestion(item)}
                  >
                    {item}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {paused && running && (
          <button
            type="button"
            onClick={() => {
              setPaused(false);
              setError("");
              setPollKey(n => n + 1);
            }}
          >
            Tiếp tục tải mô phỏng
          </button>
        )}

        <div className={showInspector ? "columns chat-layout with-inspector" : "columns chat-layout"}>
          <aside className={showCases ? "panel inbox cases-expanded" : "panel inbox"} aria-label="Danh sách hồ sơ">
            <div className="panel-head">
              <h2>Danh sách hồ sơ</h2>
              <button
                type="button"
                className="case-toggle"
                aria-expanded={showCases}
                aria-controls="case-picker"
                onClick={() => setShowCases(open => !open)}
              >
                {showCases ? "Thu gọn" : "Đổi hồ sơ"}
              </button>
            </div>
            <div id="case-picker">
              <button
                className="new-conversation"
                type="button"
                disabled={disabled}
                onClick={() => act(async () => open(workspace, view.alert.id))}
              >
                Hội thoại mới
              </button>
              {controls.length > 0 && (
                <div className="inbox-tabs" role="tablist" aria-label="Phân loại hồ sơ">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === "alerts"}
                    className={activeTab === "alerts" ? "tab active" : "tab"}
                    disabled={disabled}
                    onClick={() => setInboxTab("alerts")}
                  >
                    Cảnh báo ({workspace.alerts.length})
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === "controls"}
                    className={activeTab === "controls" ? "tab active" : "tab"}
                    disabled={disabled}
                    onClick={() => setInboxTab("controls")}
                  >
                    Đối chứng ({controls.length})
                  </button>
                </div>
              )}
              {ranking && (
                <div className="param-field inbox-ranking">
                  <label htmlFor="case-ranking">Xếp hạng cảnh báo</label>
                  <select id="case-ranking" value={rankMode} disabled={disabled}
                    onChange={event => setRankMode(event.target.value === "gnn" ? "gnn" : "rules")}>
                    <option value="rules">Theo luật</option>
                    <option value="gnn">{scopedRanking ? "Theo LedgerSAGE" : "Theo GNN thử nghiệm"}</option>
                  </select>
                </div>
              )}
              {caseGroups.filter(group => group.cases.length > 0).map(group => (
                <section key={group.label} className="case-group" aria-label={group.label || undefined}>
                  {group.label && <h3>{group.label}</h3>}
                  <div className="case-list">
                    {group.cases.map(a => (
                      <button
                        key={a.id}
                        type="button"
                        className={a.id === cid ? "case active" : "case"}
                        disabled={disabled}
                        aria-pressed={a.id === cid}
                        onClick={() => act(async () => open(workspace, a.id))}
                      >
                        <span className="case-meta">
                          <code>{a.origin === "simulator" ? "LIVE" : a.id}</code>
                          <span className={`sev sev-${a.severity}`}>{severity[a.severity]}</span>
                        </span>
                        <strong>{a.title}</strong>
                        {gnnScores?.[a.id] !== undefined &&
                          <small>{scopedRanking ? "LedgerSAGE" : "GNN"} {gnnScores[a.id].toFixed(3)}</small>}
                      </button>
                    ))}
                  </div>
                </section>
              ))}
            </div>
          </aside>

          <section id="case-assistant" className={turns.length === 0 ? "chat-main chat-empty" : "chat-main"} aria-label="Trợ lý điều tra">
            <header className="chat-header">
              <div>
                <p className="chat-case-id">Hồ sơ {view.alert.origin === "simulator" ? "LIVE" : view.alert.id}</p>
                <h2>{view.alert.title}</h2>
              </div>
              <button
                type="button"
                disabled={running}
                aria-expanded={showInspector}
                aria-controls="case-inspector"
                onClick={() => {
                  setShowDetails(open => !open);
                  if (!showDetails && matchMedia("(max-width: 1100px)").matches) {
                    requestAnimationFrame(() => document.getElementById("case-inspector")?.scrollIntoView());
                  }
                }}
              >
                {showInspector ? "Ẩn chi tiết hồ sơ" : "Xem chi tiết hồ sơ"}
              </button>
            </header>

            <div className="chat-thread" ref={threadRef} aria-live="polite" aria-label="Hội thoại">
              {turns.length === 0 && (
                <div className="chat-intro">
                  <h3>Bạn muốn điều tra điều gì?</h3>
                  <p>Đặt câu hỏi về dòng tiền hoặc thiết bị trong hồ sơ này.</p>
                </div>
              )}
              {turns.map((turn, index) => (
                <article className="chat-turn" key={index}>
                  <p className={index === turns.length - 1 ? "chat-question chat-question-new" : "chat-question"}>{turn.question}</p>
                  <div className="chat-answer">
                    <h3>Trợ lý điều tra</h3>
                    {turn.result ? (
                      <>
                        <ThinkingStatus task="analysis" elapsedMs={turn.elapsedMs} />
                        <InvestigationAnswer
                          investigation={turn.result}
                          active={index === activeTurn}
                          disabled={disabled}
                          canExplain={Boolean(workspace.can_explain)}
                          explaining={turn.explaining}
                          explanation={turn.explanation}
                          explanationElapsedMs={turn.explanationElapsedMs}
                          explanationError={turn.explanationError}
                          onExplain={() => turn.result && act(() => explainTurn(turn.result!, index))}
                          onEvidence={id => turn.result && openResult(turn.result, index, id)}
                          onOpen={() => turn.result && openResult(turn.result, index)}
                        />
                      </>
                    ) : turn.error ? <p>{turn.error}</p> : <ThinkingStatus task="analysis" />}
                  </div>
                </article>
              ))}
              {!error && suggestions.length > 0 && (
                <div className="suggestion-list" aria-label="Gợi ý câu hỏi">
                  {suggestions.map(item => (
                    <button key={item} type="button" className="chip" disabled={disabled}
                      onClick={() => pickSuggestion(item)}>{item}</button>
                  ))}
                </div>
              )}
            </div>

            <div className="chat-bottom">
              <ChatComposer
                value={question}
                onChange={setQuestion}
                onSubmit={() => void act(() => ask())}
                onStop={() => chatRequest.current?.abort()}
                inputRef={promptRef}
                mode={workspace.ai_mode === "live" ? "AI trực tuyến" : "Chế độ mẫu"}
                disabled={disabled}
                readOnly={running}
                pending={chatPending}
              />
              <details className="chat-tools">
                <summary>Thao tác nhanh</summary>
                <div className="param-grid">
                  <div className="param-field">
                    <label htmlFor="param-root">Tài khoản gốc</label>
                    <select
                      id="param-root"
                      disabled={disabled}
                      value={effectiveRoot}
                      onChange={e => setRootAccount(e.target.value)}
                    >
                      {scopeAccounts.map(acc => (
                        <option key={acc} value={acc}>
                          {displayId(acc)}{acc === view.alert.root_account_id ? " (gốc)" : ""}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="param-field">
                    <label htmlFor="param-window">Cửa sổ</label>
                    <select
                      id="param-window"
                      disabled={disabled}
                      value={windowHours}
                      onChange={e => setWindowHours(Number(e.target.value) as Plan["window_hours"])}
                    >
                      {windowOptions.map(hours => (
                        <option key={hours} value={hours}>
                          {hours} giờ
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="param-field">
                    <label htmlFor="param-hops">Số hop</label>
                    <select
                      id="param-hops"
                      disabled={disabled}
                      value={maxHops}
                      onChange={e => setMaxHops(Number(e.target.value))}
                    >
                      {hopOptions.map(hops => (
                        <option key={hops} value={hops}>
                          {hops} hop
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="tool-list">
                  {tools.map(([intent, label]) => (
                    <button
                      key={intent}
                      type="button"
                      disabled={disabled}
                      onClick={() => act(() => ask(intent))}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </details>
            </div>
            {turns.length === 0 && (
              <div className="chat-starters">
                <button
                  type="button"
                  disabled={disabled}
                  aria-label="Dùng câu hỏi gợi ý: truy vết dòng tiền"
                  onClick={() => pickSuggestion(
                    `Truy vết tiền từ ${view.alert.root_account_id} trong 24 giờ qua và xem bên nhận có chung thiết bị không`,
                  )}
                >
                  <strong>Truy vết dòng tiền</strong>
                </button>
                {extraTemplates.map(([label, prompt]) => (
                  <button key={label} type="button" disabled={disabled} onClick={() => pickSuggestion(prompt)}>
                    <strong>{label}</strong>
                  </button>
                ))}
              </div>
            )}
          </section>

          <div className="center case-inspector" id="case-inspector" hidden={!showInspector}>
            <section id="case-graph" className="panel graph-panel" aria-label="Đồ thị điều tra">
              <div className="panel-head case-heading">
                <div>
                  <p className="eyebrow">
                    {running ? "Mô phỏng trực tiếp" : "Hồ sơ " + view.alert.id}
                  </p>
                  <h2>{running ? "Sự kiện đang về" : view.alert.title}</h2>
                </div>
                {!running && (
                  <div className="score-group">
                    <span className={`sev sev-${view.alert.severity}`}>
                      {severity[view.alert.severity]}
                    </span>
                    <div className="score-card">
                      <span>Điểm ưu tiên</span>
                      <div className="score"><b>{view.alert.score}</b> / 100</div>
                      <progress value={view.alert.score} max={100} aria-label="Điểm ưu tiên" />
                    </div>
                  </div>
                )}
              </div>
              <div className="graph-toolbar">
                <h3>Đồ thị điều tra</h3>
                <span>{graph.nodes.length} thực thể · {graph.edges.length} liên kết</span>
              </div>
              <FlowGraph
                graph={graph}
                root={root}
                activeAccount={running ? undefined : effectiveRoot}
                selected={selected}
                tracePath={tracePath}
                onSelect={running ? undefined : setSelected}
                onSelectAccount={running ? undefined : setRootAccount}
              />
              <div className="legend">
                <div className="graph-key" aria-label="Chú giải đồ thị">
                  <span className="key-transfer">Tiền đi theo mũi tên</span>
                  <span className="key-association">Dùng chung thiết bị hoặc IP</span>
                </div>
                {!running && effectiveRoot !== view.alert.root_account_id && (
                  <span className="trace-pill">Gốc truy vết: <code>{displayId(effectiveRoot)}</code></span>
                )}
              </div>
              {graph.truncated && <p className="notice">Đã giới hạn phạm vi kết quả.</p>}
              {tracePaths.length > 0 && (
                <div className="trace-paths">
                  <div className="param-field">
                    <label htmlFor="trace-path">Nhánh dòng tiền</label>
                    <select
                      id="trace-path"
                      disabled={disabled}
                      value={tracePathIndex ?? ""}
                      onChange={event => {
                        const value = event.target.value;
                        setTracePathIndex(value === "" ? undefined : Number(value));
                        setSelected(undefined);
                      }}
                    >
                      <option value="">Tất cả nhánh ({tracePaths.length})</option>
                      {tracePaths.map((path, index) => {
                        const accounts = [
                          edgesById.get(path[0])?.source,
                          ...path.map(id => edgesById.get(id)?.target),
                        ];
                        return (
                          <option key={path.join("/")} value={index}>
                            {accounts.map(account => account ? displayId(account) : "").join(" → ")} ({path.map(displayId).join(" → ")})
                          </option>
                        );
                      })}
                    </select>
                  </div>
                  {tracePath && (
                    <div className="finding-ids" role="group" aria-label="Giao dịch theo thứ tự trong nhánh">
                      {tracePath.map(id => (
                        <button
                          key={id}
                          type="button"
                          disabled={disabled}
                          aria-pressed={selected === id}
                          onClick={() => setSelected(id)}
                        >
                          {displayId(id)}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </section>

            <section id="case-evidence" className="panel evidence-panel" aria-label="Bằng chứng">
              <div className="panel-head">
                <h2>Bằng chứng <span>{view.evidence.length}</span></h2>
                <button
                  type="button"
                  className="report-button"
                  disabled={disabled}
                  onClick={() =>
                    act(async () => {
                      const generated = await api.report({
                        alert_id: view.alert.id,
                        snapshot_revision: view.snapshot_revision,
                        plan,
                      });
                      setDraft({ report: generated, view, plan });
                      const reduceMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
                      requestAnimationFrame(() =>
                        document
                          .querySelector(".report")
                          ?.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth" }),
                      );
                    })
                  }
                >
                  Tạo bản nháp SAR
                </button>
              </div>
              <div className="evidence-body">
                {evidence && (
                  <dl className="evidence" aria-live="polite">
                    <div><dt>Sự kiện</dt><dd>{evidence.label} · {displayId(evidence.id)}</dd></div>
                    <div><dt>Đối tượng</dt><dd>{evidence.entity_ids.map(displayId).join(" → ")}</dd></div>
                    <div><dt>Thời điểm</dt><dd className="num">{moment(evidence.ts)} GMT+7</dd></div>
                    {evidence.amount_vnd != null && (
                      <div><dt>Số tiền</dt><dd className="evidence-amount num">{money(evidence.amount_vnd)}</dd></div>
                    )}
                    {evidence.kind === "ip_event" && <div><dt>Vai trò</dt><dd>Ngữ cảnh mạng · 0 điểm</dd></div>}
                  </dl>
                )}
                <div className="ids">
                  {view.evidence.map(event => (
                    <button
                      key={event.id}
                      type="button"
                      aria-pressed={selected === event.id}
                      disabled={disabled}
                      onClick={() => setSelected(event.id)}
                    >
                      <strong>{displayId(event.id)}</strong>
                      <span>{event.amount_vnd == null ? event.label : money(event.amount_vnd)}</span>
                    </button>
                  ))}
                </div>
                {!evidence && (
                  <small>
                    {view.evidence.length
                      ? "Chọn một sự kiện để xem chi tiết và định vị trên đồ thị."
                      : "Chưa có sự kiện trong kết quả."}
                  </small>
                )}
              </div>
            </section>

            <section className="panel facts">
              <h2>Lời trình báo</h2>
              <p>{view.reported_context}</p>
              <h3>Dấu hiệu trong {plan?.window_hours ?? 24} giờ</h3>
              {view.findings.length === 0 && <p>Chưa tìm thấy dấu hiệu phù hợp.</p>}
              {view.findings.map(f => (
                <div className="finding" key={f.rule}>
                  <div className="finding-head">
                    <span>{f.text}</span>
                    <span className={f.points > 0 ? "points points-pos" : "points"}>
                      {f.points > 0 ? `+${f.points} điểm` : "0 điểm"}
                    </span>
                  </div>
                  <div className="finding-ids">
                    {f.evidence_ids.map(id => (
                      <button
                        type="button"
                        disabled={disabled}
                        key={id}
                        aria-pressed={selected === id}
                        onClick={() => setSelected(id)}
                      >
                        {displayId(id)}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </section>
          </div>


        </div>

        {draft && (
          <Draft
            report={draft.report}
            view={draft.view}
            plan={draft.plan}
            onClose={() => setDraft(undefined)}
          />
        )}
      </main>
    </>
  );
}
