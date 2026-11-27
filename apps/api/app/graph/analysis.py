from collections import defaultdict
from datetime import timedelta

import networkx as nx

from ..contracts import AlertSummary, CaseView, Edge, Finding, Graph, Node, Plan
from .store import Case, Event


def transfers(events: list[Event]) -> nx.MultiDiGraph:
    graph = nx.MultiDiGraph()
    for event in events:
        if event.kind == "transaction" and event.status == "COMPLETED":
            graph.add_edge(event.source, event.target, key=event.id, event=event)
    return graph


def walk(graph: nx.MultiDiGraph, root: str, depth: int, cycle: bool) -> tuple[list[Event], bool]:
    paths: list[list[Event]] = []
    inspected = 0
    limited = False

    def visit(account: str, path: list[Event], seen: set[str]) -> None:
        nonlocal inspected, limited
        if account not in graph:
            return
        extended = False
        edges = sorted(graph.out_edges(account, data="event"), key=lambda edge: (edge[2].ts, edge[2].id))
        for _, dest, event in edges:
            if inspected >= 200 or len(paths) >= 12:
                limited = True
                return
            inspected += 1
            if path and event.ts <= path[-1].ts:
                continue
            if cycle and event.channel == "REFUND":
                continue
            following = [*path, event]
            if cycle and dest == root and 3 <= len(following) <= 4:
                paths.append(following)
                continue
            if dest in seen:
                continue
            extended = True
            if len(following) < depth:
                visit(dest, following, seen | {dest})
            elif not cycle:
                paths.append(following)
        if path and not extended and not cycle and len(paths) < 12:
            paths.append(path)

    visit(root, [], {root})
    return list(dict.fromkeys(event for path in paths for event in path)), limited


def shared_devices(events: list[Event], accounts: set[str], case: Case) -> list[Event]:
    by_device = defaultdict(list)
    for event in events:
        if (
            event.kind == "device_event"
            and event.source in accounts
            and event.ts >= case.as_of - timedelta(hours=24)
        ):
            by_device[event.target].append(event)
    return [e for group in by_device.values() if len({e.source for e in group}) >= 2 for e in group]


def fan_group(events: list[Event], incoming: bool) -> list[Event]:
    by_account = defaultdict(list)
    for e in events:
        if e.kind == "transaction" and e.status == "COMPLETED":
            by_account[e.target if incoming else e.source].append(e)
    span = timedelta(minutes=30 if incoming else 15)
    for group in by_account.values():
        for i, first in enumerate(group):
            window = [e for e in group[i:] if e.ts <= first.ts + span]
            peers = {e.source if incoming else e.target for e in window}
            if len(peers) >= (4 if incoming else 3):
                return window
    return []


def new_device(case: Case, events: list[Event]) -> list[Event]:
    for login in events:
        if login.kind != "device_event":
            continue
        history = {
            e.target
            for e in case.events
            if e.kind == "device_event" and e.source == login.source and e.ts < login.ts
        }
        if not history or login.target in history:
            continue
        for tx in events:
            if (
                tx.kind == "transaction"
                and tx.source == login.source
                and tx.status == "COMPLETED"
                and login.ts < tx.ts <= login.ts + timedelta(minutes=30)
            ):
                return [login, tx]
    return []


def analyze(case: Case, plan: Plan) -> tuple[list[Event], list[Finding], bool]:
    events = sorted(
        (e for e in case.events if case.as_of - timedelta(hours=plan.window_hours) <= e.ts <= case.as_of),
        key=lambda e: (e.ts, e.id),
    )
    graph = transfers(events)
    findings = []
    selected = []
    limited = False

    def add(rule: str, text: str, points: int, matches: list[Event]) -> None:
        if matches:
            findings.append(
                Finding(rule=rule, text=text, points=points, evidence_ids=[e.id for e in matches])
            )
            selected.extend(matches)

    if plan.intent == "trace_flow":
        traced, limited = walk(graph, plan.root_account_id, plan.max_hops, False)
        add("trace_flow", "Các giao dịch nối tiếp theo chiều và thời gian chuyển tiền.", 0, traced)
        if plan.include_shared_devices:
            accounts = {e.target for e in traced}
            add(
                "shared_device",
                "Các tài khoản nhận có cùng thiết bị.",
                25,
                shared_devices(events, accounts, case),
            )
    elif plan.intent == "shared_device":
        add(
            "shared_device",
            "Các tài khoản trong hồ sơ có cùng thiết bị.",
            25,
            shared_devices(events, case.accounts(), case),
        )
    else:
        cycles, limited = walk(graph, plan.root_account_id, 4, True)
        add("cycle", "Giao dịch tạo vòng có thứ tự thời gian.", 20, cycles)
        if plan.intent == "case_summary":
            add(
                "shared_device",
                "Các tài khoản trong hồ sơ có cùng thiết bị.",
                25,
                shared_devices(events, case.accounts(), case),
            )
            incoming = fan_group(events, True)
            add("fan_in", "Ít nhất bốn nguồn gửi đến một tài khoản trong 30 phút.", 20, incoming)
            add(
                "fan_out",
                "Ít nhất ba đích nhận từ một tài khoản trong 15 phút.",
                5 if incoming else 20,
                fan_group(events, False),
            )
            add(
                "new_device",
                "Thiết bị lần đầu xuất hiện trước giao dịch đi trong 30 phút.",
                15,
                new_device(case, events),
            )
            selected.extend(events)
    return list(dict.fromkeys(selected)), findings, limited


def summary(case: Case) -> AlertSummary:
    _, findings, _ = analyze(case, Plan(intent="case_summary", root_account_id=case.root))
    score = min(100, sum(f.points for f in findings))
    severity = "HIGH" if score >= 45 else "MEDIUM" if score >= 25 else "LOW"
    return AlertSummary(
        id=case.id,
        title=case.title,
        root_account_id=case.root,
        as_of=case.as_of,
        origin=case.origin,
        score=score,
        severity=severity,
    )


def execute(case: Case, plan: Plan, revision: str) -> CaseView:
    events, findings, limited = analyze(case, plan)
    nodes = {plan.root_account_id: Node(id=plan.root_account_id, label=plan.root_account_id, kind="account")}
    kinds = {
        "transaction": ("TRANSFERRED_TO", "account"),
        "device_event": ("USED_DEVICE", "device"),
        "ip_event": ("CONNECTED_FROM_IP", "ip"),
    }
    edges, evidence = [], []
    for event in events:
        if len(edges) >= 120 or len(nodes.keys() | {event.source, event.target}) > 60:
            limited = True
            continue
        edge_kind, target_kind = kinds[event.kind]
        for entity, kind in [(event.source, "account"), (event.target, target_kind)]:
            nodes.setdefault(entity, Node(id=entity, label=entity, kind=kind))
        edges.append(
            Edge(
                id=event.id, source=event.source, target=event.target, kind=edge_kind, evidence_ids=[event.id]
            )
        )
        evidence.append(event.evidence())
    ids = {e.id for e in evidence}
    findings = [f for f in findings if ids.issuperset(f.evidence_ids)]
    highlight = list(dict.fromkeys(eid for f in findings for eid in f.evidence_ids))
    graph = Graph(nodes=list(nodes.values()), edges=edges, highlight_edge_ids=highlight, truncated=limited)
    return CaseView(
        snapshot_revision=revision,
        alert=summary(case),
        reported_context=case.context,
        graph=graph,
        findings=findings,
        evidence=sorted(evidence, key=lambda e: (e.ts, e.id)),
    )
