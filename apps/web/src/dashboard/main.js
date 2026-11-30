import "../style.css";
import "./dashboard.css";
import { ApiError, api } from "./api.js";
import { syncComposer } from "./composer.js";
import { accounts, branchButtons, detail, evidenceDetail } from "./detail.js";
import { handleNavigationKeys, positionPills } from "./lucian-navigation.js";
import { html, render } from "./markup.js";
import { overview, updateQueue } from "./overview.js";
import { downloadReport, reportPanel } from "./report.js";

const screen = document.querySelector("#dashboard-screen");
const notice = document.querySelector("#dashboard-notice");
const shell = document.querySelector("#dashboard");
const state = { filter: "alerts", nav: "overview", search: "", paused: false, assistantOpen: true };
let routeRequest;
let pollController;
let graph;
let busy = false;
let pendingCase;
let overviewPosition = { y: 0 };
let evidenceOrigin;

history.scrollRestoration = "manual";

function currentId() {
  const match = location.hash.match(/^#ho-so\/([^/]+)$/);
  if (!match) return undefined;
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return undefined;
  }
}

function showNotice(message, { retry, suggestions = [] } = {}) {
  render(notice, message ? html`<div class="notice dashboard-notice" role="alert">
    <p>${message}</p>
    <div class="actions">
      ${retry ? html`<button data-action="retry">Thử lại</button>` : ""}
      ${suggestions.map(prompt => html`<button data-prompt="${prompt}">${prompt}</button>`)}
    </div></div>` : html``);
}

async function restoreWorkspace(signal) {
  try {
    return await api.workspace(signal);
  } catch (error) {
    if (error.status !== 401 || signal?.aborted) throw error;
    return api.enter(signal);
  }
}

function clearDetail() {
  graph?.destroy();
  graph = undefined;
  evidenceOrigin = undefined;
  Object.assign(state, { view: undefined, summary: undefined, draft: undefined });
}

function openCase(view) {
  Object.assign(state, {
    view, summary: view, plan: undefined, source: undefined, selected: undefined,
    pathIndex: undefined, question: "", panel: "flow", dock: "timeline",
    graphExpanded: false, graphLayout: "flow", submittedQuestion: undefined, draft: undefined,
    params: { root: view.alert.root_account_id, hours: 24, hops: 3 },
  });
  drawCase();
}

function updateNavigation() {
  const location = state.view ? `Hồ sơ ${state.view.alert.id}` : {
    overview: "Tổng quan", alerts: "Hồ sơ cảnh báo", controls: "Hồ sơ đối chứng",
  }[state.nav];
  document.querySelector("#workspace-location").textContent = location;
  for (const button of shell.querySelectorAll("[data-queue-filter]")) {
    const group = state.view ? (state.view.alert.origin === "control" ? "controls" : "alerts") : state.nav;
    if (button.dataset.queueFilter === group) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  for (const count of shell.querySelectorAll("[data-count]")) {
    count.textContent = state.workspace[count.dataset.count].length;
    count.hidden = false;
  }
  positionPills(shell);
}

async function navigate() {
  if (!state.workspace) return;
  routeRequest?.abort();
  routeRequest = new AbortController();
  const { signal } = routeRequest;
  const id = currentId();
  clearDetail();
  showNotice();
  if (!id) {
    drawOverview();
    const previousLink = [...screen.querySelectorAll("[data-case]")]
      .find(row => row.dataset.case === overviewPosition.id)?.querySelector("a");
    const shortcut = [...screen.querySelectorAll("[data-overview-case]")]
      .find(link => link.dataset.overviewCase === overviewPosition.id);
    (previousLink ?? shortcut ?? screen.querySelector("h1")).focus({ preventScroll: true });
    window.scrollTo(0, overviewPosition.y);
    return;
  }

  window.scrollTo(0, 0);
  render(screen, html`<p role="status">Đang tải hồ sơ…</p>`);
  try {
    await loadCase(id, signal);
  } catch (error) {
    if (!signal.aborted) {
      if (error.status === 404) return returnToOverview(error.message);
      render(screen, html`<a class="back-link" href="#">← Tổng quan vận hành</a>`);
      showNotice(error.message, { retry: true });
    }
  }
}

async function loadCase(id, signal) {
  let view;
  try {
    view = await api.view(id, state.workspace.snapshot_revision, signal);
  } catch (error) {
    if (signal.aborted || ![401, 409].includes(error.status)) throw error;
    const current = await restoreWorkspace(signal);
    if (signal.aborted) return;
    state.workspace = current;
    view = await api.view(id, current.snapshot_revision, signal);
  }
  if (signal.aborted) return;
  openCase(view);
  screen.querySelector("h1").focus({ preventScroll: true });
}

async function returnToOverview(message) {
  history.replaceState(null, "", location.pathname + location.search);
  await navigate();
  if (message) showNotice(message);
}

async function initialize() {
  render(screen, html`<p role="status">Đang mở phiên làm việc…</p>`);
  showNotice();
  try {
    state.workspace = await restoreWorkspace();
    await navigate();
    syncPolling();
  } catch (error) {
    render(screen, html``);
    showNotice(error.message, { retry: true });
  }
}

function drawOverview() {
  updateNavigation();
  const oldSearch = screen.querySelector("#case-search");
  const keepSearchFocus = oldSearch && document.activeElement === oldSearch;
  render(screen, overview(state));
  updateQueue(screen, state);
  positionPills(screen);
  if (keepSearchFocus) screen.querySelector("#case-search").focus({ preventScroll: true });
}

function drawCase(focusSelector) {
  updateNavigation();
  graph?.destroy();
  graph = undefined;
  evidenceOrigin = undefined;
  render(screen, detail(state));
  positionPills(screen);
  syncComposer(screen.querySelector("#ask-form"));
  updateSelection();
  const canvas = screen.querySelector(".graph-canvas");
  if (state.view.graph.nodes.length) {
    import("./graph.js").then(({ createGraph }) => {
      if (!canvas.isConnected) return;
      graph = createGraph(canvas, {
        onEvidence: id => selectEvidence(id, canvas),
        onAccount: id => {
          const select = screen.querySelector("#param-root");
          if (accounts(state.view).includes(id)) {
            select.value = id;
            state.params.root = id;
            highlightGraph();
          }
        },
      });
      arrangeGraph();
      screen.querySelector("#graph-status").hidden = true;
    }).catch(() => {
      if (canvas.isConnected) screen.querySelector("#graph-status").textContent =
        "Không thể tải đồ thị. Bạn vẫn có thể mở mã trong danh sách bằng chứng.";
    });
  }
  if (focusSelector) screen.querySelector(focusSelector)?.focus({ preventScroll: true });
}

function highlightGraph() {
  const highlighted = graph?.highlight({
    selected: state.selected,
    tracePath: state.view.trace_paths?.[state.pathIndex],
    activeAccount: state.params.root,
    root: state.view.alert.root_account_id,
  });
  const status = screen.querySelector("#graph-selection");
  status.textContent = highlighted ? `Đang tô sáng ${state.selected}` : "";
  status.hidden = !highlighted;
}

function arrangeGraph() {
  graph?.setGraph(state.view.graph, state.view.alert.root_account_id, state.graphLayout);
  highlightGraph();
}

function setPanel(panel) {
  state.panel = panel;
  screen.querySelector(".investigation-grid").dataset.mobilePanel = panel;
  for (const button of screen.querySelectorAll("[data-panel]")) {
    button.setAttribute("aria-pressed", String(button.dataset.panel === panel));
  }
  positionPills(screen);
  if (panel === "assistant") syncComposer(screen.querySelector("#ask-form"));
}

function setDock(dock) {
  state.dock = dock;
  for (const button of screen.querySelectorAll(".dock-bar [data-dock]")) {
    const active = button.dataset.dock === dock;
    button.setAttribute("aria-pressed", String(active));
    document.getElementById(button.getAttribute("aria-controls")).hidden = !active;
  }
  positionPills(screen);
}

function updateSelection() {
  const branch = screen.querySelector("#branch-ids");
  if (branch) render(branch, branchButtons(state.view, state.pathIndex, state.selected));
  render(screen.querySelector("#evidence-details"), evidenceDetail(state.view, state.summary, state.selected));
  screen.querySelector("#show-evidence-graph").hidden = !state.selected ||
    !state.view.graph.edges.some(edge => edge.evidence_ids.includes(state.selected));
  screen.querySelector("#return-evidence").hidden = !evidenceOrigin;
  for (const button of screen.querySelectorAll("[data-evidence]")) {
    button.setAttribute("aria-pressed", String(button.dataset.evidence === state.selected));
  }
  highlightGraph();
}

function selectEvidence(id, origin) {
  state.selected = id;
  const mobile = matchMedia("(max-width: 760px)").matches;
  const panel = state.panel;
  const y = window.scrollY;
  if (mobile && panel !== "evidence") {
    const group = origin.parentElement;
    evidenceOrigin = () => {
      setPanel(panel);
      const replacement = group.id === "branch-ids" || !origin.isConnected
        ? [...screen.querySelectorAll("#branch-ids [data-evidence]")].find(button => button.dataset.evidence === id)
        : origin;
      (replacement ?? screen.querySelector(`[data-panel="${panel}"]`)).focus({ preventScroll: true });
      window.scrollTo(0, y);
    };
    setPanel("evidence");
  }
  updateSelection();
  const details = screen.querySelector("#evidence-details");
  details.focus({ preventScroll: true });
  details.scrollIntoView({ block: "nearest" });
}

function syncPolling() {
  pollController?.abort();
  if (state.workspace.phase !== "running" || state.paused) return;
  pollController = new AbortController();
  const { signal } = pollController;
  const deadline = performance.now() + 8000;
  async function poll() {
    if (signal.aborted) return;
    try {
      const next = await api.workspace(signal);
      if (signal.aborted) return;
      state.workspace = next;
      if (next.phase !== "running") {
        if (!currentId()) drawOverview();
        else if (state.view?.snapshot_revision !== next.snapshot_revision) {
          if (busy) pendingCase = currentId();
          else await navigate();
        }
        return;
      }
      if (performance.now() < deadline) {
        setTimeout(poll, 750);
        return;
      }
    } catch (error) {
      if (signal.aborted) return;
      showNotice(error.message, { retry: true });
    }
    state.paused = true;
    if (!currentId()) drawOverview();
  }
  setTimeout(poll, 750);
}

async function run(operation) {
  if (busy) return;
  busy = true;
  screen.setAttribute("aria-busy", "true");
  showNotice();
  const id = currentId();
  try {
    await operation();
  } catch (error) {
    if (id !== currentId()) return;
    if ([401, 409].includes(error.status)) {
      try {
        state.workspace = await restoreWorkspace();
        await navigate();
        syncPolling();
      } catch (refreshError) {
        showNotice(refreshError.message, { retry: true });
        return;
      }
    }
    showNotice(error.message, { suggestions: error instanceof ApiError ? error.suggestions : [] });
  } finally {
    busy = false;
    screen.removeAttribute("aria-busy");
    const refresh = pendingCase && currentId() === pendingCase;
    pendingCase = undefined;
    if (refresh && state.view?.snapshot_revision !== state.workspace.snapshot_revision) await navigate();
  }
}

async function ask(intent) {
  const { view, params, question } = state;
  if (!view || (!intent && !question.trim())) return;
  const route = routeRequest;
  const body = { alert_id: view.alert.id, snapshot_revision: view.snapshot_revision };
  if (intent) {
    body.quick_plan = {
      intent,
      root_account_id: ["case_summary", "shared_device"].includes(intent) ? view.alert.root_account_id : params.root,
      window_hours: params.hours,
      max_hops: params.hops,
      include_shared_devices: intent === "trace_flow",
    };
  } else {
    body.prompt = question.trim();
  }
  const submit = screen.querySelector('#ask-form [type="submit"]');
  if (!intent) submit.textContent = "Đang phân tích…";
  let investigation;
  try {
    investigation = await api.investigate(body);
  } finally {
    if (submit.isConnected) submit.textContent = "Phân tích";
  }
  if (route.signal.aborted) return;
  const { result, plan, plan_source } = investigation;
  const root = accounts(result).includes(plan.root_account_id) ? plan.root_account_id : result.alert.root_account_id;
  Object.assign(state, {
    view: result, plan, source: plan_source, selected: undefined, pathIndex: undefined, draft: undefined,
    submittedQuestion: intent ? undefined : question.trim(),
    params: { root, hours: plan.window_hours, hops: plan.max_hops },
  });
  drawCase(intent ? `[data-intent="${intent}"]` : '#ask-form [type="submit"]');
}

function drawReport(focus) {
  const container = screen.querySelector("#sar");
  render(container, state.draft ? reportPanel(state.draft) : html``);
  if (focus) container.querySelector(focus)?.focus();
}

async function generateReport() {
  const { view, plan } = state;
  const route = routeRequest;
  const report = await api.report({
    alert_id: view.alert.id, snapshot_revision: view.snapshot_revision, plan,
  });
  if (route.signal.aborted) return;
  state.draft = { view, plan, report, raw: false };
  drawReport("#report-title");
}

const actions = {
  "toggle-assistant": () => {
    state.assistantOpen = !state.assistantOpen;
    const grid = screen.querySelector(".investigation-grid");
    grid.dataset.assistantOpen = String(state.assistantOpen);
    grid.querySelector("#assistant-content").hidden = !state.assistantOpen;
    grid.querySelector(".assistant-reopen").hidden = state.assistantOpen;
    if (state.assistantOpen) syncComposer(grid.querySelector("#ask-form"));
    for (const button of grid.querySelectorAll('[data-action="toggle-assistant"]')) {
      button.setAttribute("aria-expanded", String(state.assistantOpen));
    }
    grid.querySelector(state.assistantOpen ? ".assistant-close" : ".assistant-reopen").focus({ preventScroll: true });
  },
  "show-evidence-graph": () => {
    setPanel("flow");
    screen.querySelector(".graph-canvas").focus();
  },
  retry: () => state.workspace ? run(async () => {
    state.workspace = await restoreWorkspace();
    await navigate();
    syncPolling();
  }) : initialize(),
  simulate: () => run(async () => {
    state.workspace = await api.start();
    state.paused = false;
    state.filter = "alerts";
    state.search = "";
    if (!currentId()) drawOverview();
    syncPolling();
  }),
  reset: () => run(async () => {
    state.workspace = await api.reset();
    state.paused = false;
    state.filter = "alerts";
    state.search = "";
    overviewPosition = { y: 0 };
    syncPolling();
    await returnToOverview();
  }),
  resume: () => {
    state.paused = false;
    showNotice();
    drawOverview();
    syncPolling();
  },
  explain: () => {
    setPanel("flow");
    setDock("explain");
    screen.querySelector("#case-explanation-title")?.focus();
  },
  "toggle-sidebar": () => {
    const collapsed = shell.classList.toggle("nav-collapsed");
    shell.querySelector(".workspace-nav").classList.toggle("is-rail", collapsed);
    const button = shell.querySelector('[data-action="toggle-sidebar"]');
    button.setAttribute("aria-expanded", String(!collapsed));
    button.setAttribute("aria-label", collapsed ? "Mở rộng thanh điều hướng" : "Thu gọn thanh điều hướng");
    button.title = button.getAttribute("aria-label");
  },
  "expand-graph": () => {
    state.graphExpanded = !state.graphExpanded;
    screen.querySelector("#graph-stage").classList.toggle("graph-expanded", state.graphExpanded);
    const button = screen.querySelector('[data-action="expand-graph"]');
    button.setAttribute("aria-expanded", String(state.graphExpanded));
    button.textContent = state.graphExpanded ? "Thu gọn đồ thị" : "Mở rộng đồ thị";
  },
  "zoom-in": () => graph?.zoom(1.3),
  "zoom-out": () => graph?.zoom(1 / 1.3),
  fit: () => graph?.fit(),
  report: () => run(generateReport),
  "return-evidence": () => {
    evidenceOrigin?.();
    evidenceOrigin = undefined;
    screen.querySelector("#return-evidence").hidden = true;
  },
  "toggle-report": () => {
    state.draft.raw = !state.draft.raw;
    drawReport('[data-action="toggle-report"]');
  },
  download: () => downloadReport(state.draft.report),
  print: () => window.print(),
  "close-report": () => {
    state.draft = undefined;
    drawReport();
    screen.querySelector('[data-action="report"]').focus();
  },
};

function setQuestion(value) {
  state.question = value;
  screen.querySelector("#question").value = value;
  syncComposer(screen.querySelector("#ask-form"));
}

shell.addEventListener("click", event => {
  if (event.target.closest(".skip-link")) {
    event.preventDefault();
    screen.focus();
    return;
  }
  const link = event.target.closest("[data-case] a, [data-overview-case]");
  if (link && event.button === 0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
    overviewPosition = { id: link.dataset.overviewCase ?? link.closest("[data-case]").dataset.case, y: window.scrollY };
  }
  const button = event.target.closest("button");
  if (!button) return;
  const { action, filter, panel, prompt, evidence, intent, dock, queueFilter, layout } = button.dataset;
  if (queueFilter && state.workspace) {
    state.nav = queueFilter;
    state.filter = queueFilter === "controls" ? "controls" : "alerts";
    state.search = "";
    overviewPosition = { y: 0 };
    if (currentId()) location.hash = "";
    else {
      drawOverview();
      screen.querySelector("h1").focus();
    }
  } else if (filter) {
    state.filter = filter;
    state.nav = filter === "controls" ? "controls" : "alerts";
    updateNavigation();
    updateQueue(screen, state);
    positionPills(screen);
  } else if (panel) {
    setPanel(panel);
  } else if (dock) {
    setPanel("flow");
    setDock(dock);
    if (!button.closest(".dock-bar")) document.getElementById(`dock-${dock}`).querySelector("h2").focus();
  } else if (layout && state.graphLayout !== layout) {
    state.graphLayout = layout;
    for (const option of screen.querySelectorAll("[data-layout]")) {
      option.setAttribute("aria-pressed", String(option.dataset.layout === layout));
    }
    arrangeGraph();
  } else if (prompt) {
    setPanel("assistant");
    if (!state.assistantOpen) actions["toggle-assistant"]();
    setQuestion(prompt);
    showNotice();
    screen.querySelector("#question").focus();
  } else if (evidence) {
    selectEvidence(evidence, button);
  } else if (intent) {
    run(() => ask(intent));
  } else if (action) {
    actions[action]?.();
  }
});

screen.addEventListener("input", ({ target }) => {
  if (target.id === "case-search") {
    state.search = target.value;
    updateQueue(screen, state);
  } else if (target.id === "question") {
    state.question = target.value;
    syncComposer(target.form);
  }
});

screen.addEventListener("change", ({ target }) => {
  const { id, value } = target;
  if (id === "trace-path") {
    state.pathIndex = value === "" ? undefined : Number(value);
    state.selected = undefined;
    evidenceOrigin = undefined;
    updateSelection();
  } else if (id === "param-root") {
    state.params.root = value;
    highlightGraph();
  } else if (id === "param-window") {
    state.params.hours = Number(value);
  } else if (id === "param-hops") {
    state.params.hops = Number(value);
  }
});

screen.addEventListener("submit", event => {
  if (event.target.id !== "ask-form") return;
  event.preventDefault();
  if (event.target.querySelector('[type="submit"]').disabled) return;
  run(() => ask());
});

window.addEventListener("hashchange", navigate);
window.addEventListener("resize", () => positionPills(shell));
shell.addEventListener("keydown", handleNavigationKeys);
initialize();
