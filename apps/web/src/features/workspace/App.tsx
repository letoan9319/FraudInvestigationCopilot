import { useEffect, useRef, useState } from "react";
import { api, ApiError, type CaseView, type Investigation, type Plan, type Report, type Workspace } from "../../api/client";
import { FlowGraph } from "../graph/FlowGraph";
import { Draft } from "../reports/Draft";
import { CaseExplanation } from "./CaseExplanation";
import preview from "../../../../../packages/contracts/fixtures/a01.json";

const example = preview as CaseView;
const tools: [Plan["intent"], string][] = [
  ["trace_flow", "Truy vết dòng tiền"],
  ["shared_device", "Thiết bị chung"],
  ["cycle", "Vòng chuyển tiền"],
  ["case_summary", "Tóm tắt hồ sơ"],
];
const extraTemplates: [string, string][] = [
  ["Hỏi: thiết bị chung", "Những tài khoản nào trong hồ sơ này dùng chung thiết bị trong 24 giờ qua?"],
  ["Hỏi: vòng chuyển tiền", "Hồ sơ này có vòng chuyển tiền nào trong 24 giờ qua?"],
  ["Hỏi: tóm tắt & bằng chứng", "Tóm tắt hồ sơ này và cho tôi xem những giao dịch làm bằng chứng"],
];
const windowOptions: Plan["window_hours"][] = [1, 6, 24, 72];
const hopOptions = [1, 2, 3] as const;
const severity = { LOW: "Thấp", MEDIUM: "Trung bình", HIGH: "Cao" } as const;
const planSources: Record<Investigation["plan_source"], string> = {
  gemini: "AI · Gemini",
  deepseek: "AI · DeepSeek",
  template: "Câu hỏi mẫu",
  quick_action: "Thao tác trực tiếp",
};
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
  const [caseSummary, setCaseSummary] = useState<CaseView>();
  const [restoring, setRestoring] = useState(true);
  const [inboxTab, setInboxTab] = useState<"alerts" | "controls">("alerts");
  const [plan, setPlan] = useState<Plan>();
  const [source, setSource] = useState("");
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
  const promptRef = useRef<HTMLTextAreaElement>(null);
  const evidenceDetailsRef = useRef<HTMLDivElement>(null);
  const [pollKey, setPollKey] = useState(0);
  const [paused, setPaused] = useState(false);

  const phase = workspace?.phase;
  const runId = workspace?.run_id;
  const cid = view?.alert.id;
  const rev = workspace?.snapshot_revision;
  const summary = caseSummary?.alert.id === cid && caseSummary?.snapshot_revision === view?.snapshot_revision
    ? caseSummary
    : undefined;
  const currentEvidence = view?.evidence.find(e => e.id === selected);
  const evidence = currentEvidence ?? summary?.evidence.find(e => e.id === selected);

  function openExplanationEvidence(id: string) {
    setSelected(id);
    requestAnimationFrame(() => evidenceDetailsRef.current?.focus());
  }

  function showCase(next: CaseView) {
    setCaseSummary(next);
    setView(next);
    setPlan(undefined);
    setSelected(undefined);
    setTracePathIndex(undefined);
    setDraft(undefined);
    setSource("");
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

  async function ask(intent?: Plan["intent"]) {
    if (!view || !cid || !rev) return;
    const ref = { alert_id: cid, snapshot_revision: rev };
    const wholeCase = intent === "case_summary" || intent === "shared_device";
    const result = intent
      ? await api.investigate({
          ...ref,
          quick_plan: {
            intent,
            root_account_id: wholeCase ? view.alert.root_account_id : effectiveRoot,
            window_hours: windowHours,
            max_hops: maxHops,
            include_shared_devices: intent === "trace_flow",
          },
        })
      : await api.investigate({ ...ref, prompt: question });
    setView(result.result);
    setPlan(result.plan);
    setRootAccount(result.plan.root_account_id);
    setWindowHours(result.plan.window_hours);
    setMaxHops(result.plan.max_hops);
    setSelected(undefined);
    setTracePathIndex(undefined);
    setDraft(undefined);
    setSuggestions([]);
    setSource(planSources[result.plan_source] ?? "Câu hỏi mẫu");
  }

  function pickSuggestion(text: string) {
    setQuestion(text);
    setError("");
    setSuggestions([]);
    promptRef.current?.focus();
  }

  const running = phase === "running";
  const disabled = busy || running;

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
  const visibleCases = activeTab === "controls" ? controls : workspace.alerts;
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
      <main className="desk">
        <header className="desk-title">
          <div>
            <p className="eyebrow">Không gian điều tra</p>
            <h1>Sổ hồ sơ</h1>
          </div>
          <div className="actions">
            <button
              type="button"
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

        <div className="columns">
          <aside className="panel inbox">
            <div className="panel-head">
              <h2>{activeTab === "controls" ? "Đối chứng" : "Cảnh báo"}</h2>
              <b>{visibleCases.length}</b>
            </div>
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
            <div className="case-list">
              {visibleCases.map(a => (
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
                </button>
              ))}
            </div>
          </aside>

          <div className="center">
            <section className="panel">
              <div className="panel-head">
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
                    <span className="score">
                      <b>{view.alert.score}</b> / 100
                    </span>
                  </div>
                )}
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
                <span>{graph.nodes.length} thực thể · {graph.edges.length} liên kết · Mũi tên chỉ chiều sự kiện</span>
                {!running && effectiveRoot !== view.alert.root_account_id && (
                  <span className="trace-pill">Gốc truy vết: <code>{effectiveRoot}</code></span>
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
                            {accounts.join(" → ")} ({path.join(" → ")})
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
                          {id}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </section>

            <section className="panel facts">
              <p className="eyebrow">Lời trình báo</p>
              <p>{view.reported_context}</p>
              {summary && (
                <CaseExplanation
                  summary={summary}
                  selected={selected}
                  disabled={disabled}
                  onSelect={openExplanationEvidence}
                />
              )}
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
                        {id}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </section>
          </div>

          <aside className="side">
            <section className="panel controls">
              <p className="eyebrow">
                {workspace.ai_mode === "live" ? "Trợ lý AI trực tuyến" : "Chế độ mẫu"}
              </p>
              <h2>Trợ lý điều tra</h2>
              <label htmlFor="question">Câu hỏi tiếng Việt</label>
              <textarea
                ref={promptRef}
                id="question"
                maxLength={500}
                value={question}
                onChange={e => setQuestion(e.target.value)}
                placeholder="Chọn câu gợi ý để bắt đầu"
              />
              <button
                type="button"
                className="text-button"
                disabled={disabled}
                onClick={() =>
                  setQuestion(
                    `Truy vết tiền từ ${view.alert.root_account_id} trong 24 giờ qua và xem bên nhận có chung thiết bị không`,
                  )
                }
              >
                Dùng câu hỏi gợi ý
              </button>
              <div className="prompt-chips">
                {extraTemplates.map(([label, text]) => (
                  <button
                    key={label}
                    type="button"
                    className="chip"
                    disabled={disabled}
                    onClick={() => setQuestion(text)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <button
                type="button"
                className="primary"
                disabled={disabled || !question.trim()}
                onClick={() => act(() => ask())}
              >
                Phân tích
              </button>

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
                        {acc === view.alert.root_account_id ? `${acc} (gốc)` : acc}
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
              {source && (
                <small role="status">
                  {source} · {plan?.window_hours} giờ
                  {plan && plan.root_account_id !== view.alert.root_account_id
                    ? ` · gốc ${plan.root_account_id}`
                    : ""}
                </small>
              )}
            </section>

            <section className="panel controls">
              <h2>Bằng chứng</h2>
              <div className="ids">
                {view.evidence.map(e => (
                  <button
                    key={e.id}
                    type="button"
                    aria-pressed={selected === e.id}
                    disabled={disabled}
                    onClick={() => setSelected(e.id)}
                  >
                    {e.id}
                  </button>
                ))}
              </div>
              <div
                id="evidence-details"
                ref={evidenceDetailsRef}
                tabIndex={-1}
                role="region"
                aria-label="Chi tiết bằng chứng"
              >
                {evidence ? (
                  <dl className="evidence">
                    <dt>{evidence.label} · {evidence.id}</dt>
                    <dd>{evidence.entity_ids.join(" → ")}</dd>
                    <dd className="num">{moment(evidence.ts)} GMT+7</dd>
                    {evidence.amount_vnd != null && <dd className="num">{money(evidence.amount_vnd)}</dd>}
                    {evidence.kind === "ip_event" && <dd>Ngữ cảnh mạng · 0 điểm</dd>}
                    {!currentEvidence && <dd>Bằng chứng từ bản tóm tắt hồ sơ</dd>}
                  </dl>
                ) : (
                  <small>
                    {view.evidence.length
                      ? "Chọn mã để xem sự kiện gốc."
                      : "Chưa có sự kiện trong kết quả."}
                  </small>
                )}
              </div>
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
            </section>
          </aside>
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
