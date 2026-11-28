from collections import defaultdict
from datetime import timedelta
from functools import lru_cache
from typing import Literal

import networkx as nx

from ..contracts import AlertSummary, CaseView, Edge, Finding, Graph, Node, Plan
from .store import Case, Event


def transfers(events: list[Event]) -> nx.MultiDiGraph:
    graph = nx.MultiDiGraph()
    for event in events:
        if event.kind == "transaction" and event.status == "COMPLETED":
            graph.add_edge(event.source, event.target, key=event.id, event=event)
    return graph


def walk(
    graph: nx.MultiDiGraph,
    root: str,
    depth: int,
    cycle: bool,
    exclude: set[str] | None = None,
) -> tuple[list[list[Event]], bool]:
    paths: list[list[Event]] = []
    inspected = 0
    limited = False

    def visit(account: str, path: list[Event], seen: set[str]) -> None:
        nonlocal inspected, limited
        recorded_before = len(paths)
        if account in graph:
            edges = sorted(
                graph.out_edges(account, data="event"),
                key=lambda edge: (edge[2].ts, edge[2].id),
            )
            for _, dest, event in edges:
                if inspected >= 200 or len(paths) >= 12:
                    limited = True
                    break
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
                if len(following) < depth:
                    visit(dest, following, seen | {dest})
                elif not cycle:
                    paths.append(following)
        if path and not cycle and len(paths) == recorded_before and len(paths) < 12:
            paths.append(path)

    initial_seen = {root} | (exclude or set())
    visit(root, [], initial_seen)
    return paths, limited


def find_cycles(
    graph: nx.MultiDiGraph,
    accounts: set[str],
    case_root: str,
    required_account: str | None = None,
) -> tuple[list[Event], bool]:
    cycles: list[list[Event]] = []
    seen_keys: set[tuple[str, ...]] = set()
    limited = False

    candidates = [
        acc
        for acc in sorted(accounts)
        if acc in graph and graph.in_degree(acc) > 0 and graph.out_degree(acc) > 0
    ]

    def _search_start(start: str, exclude: set[str], budget: int) -> tuple[list[list[Event]], bool]:
        start_paths: list[list[Event]] = []
        inspected = 0
        hit_limit = False

        def visit(account: str, path: list[Event], seen: set[str]) -> None:
            nonlocal inspected, hit_limit
            edges = sorted(
                graph.out_edges(account, data="event"),
                key=lambda edge: (edge[2].ts, edge[2].id),
            )
            for _, dest, event in edges:
                if inspected >= 200 or len(start_paths) >= budget:
                    hit_limit = True
                    break
                inspected += 1
                if path and event.ts <= path[-1].ts:
                    continue
                if event.channel == "REFUND":
                    continue
                following = [*path, event]
                if dest == start and 3 <= len(following) <= 4:
                    start_paths.append(following)
                    continue
                if dest in seen:
                    continue
                if len(following) < 4:
                    visit(dest, following, seen | {dest})

        visit(start, [], {start} | exclude)
        return start_paths, hit_limit

    for start in candidates:
        remaining = 12 - len(cycles)
        if remaining <= 0:
            limited = True
            break
        # Anchor any cycle containing case_root at case_root so reversed return legs
        # cannot masquerade as a cycle starting from an intermediate node.
        exclude = {case_root} if start != case_root else set()
        start_paths, hit_limit = _search_start(start, exclude, remaining)
        if hit_limit:
            limited = True
        for path in start_paths:
            if required_account is not None and required_account not in {e.source for e in path}:
                continue
            key = tuple(sorted(e.id for e in path))
            if key not in seen_keys:
                seen_keys.add(key)
                cycles.append(path)

    return list(dict.fromkeys(event for path in cycles for event in path)), limited


def shared_devices(events: list[Event], accounts: set[str], case: Case) -> list[Event]:
    by_device: dict[str, list[Event]] = defaultdict(list)
    for event in events:
        if event.kind == "device_event" and event.source in accounts:
            by_device[event.target].append(event)

    span = timedelta(hours=24)
    matched: list[Event] = []
    for group in by_device.values():
        ordered = sorted(group, key=lambda e: (e.ts, e.id))
        for i, first in enumerate(ordered):
            window = [e for e in ordered[i:] if e.ts <= first.ts + span]
            window_accounts = {e.source for e in window}
            if len(window_accounts) < 2:
                continue
            if case.is_merchant_settlement_pair(window_accounts):
                continue
            matched.extend(window)
    return list(dict.fromkeys(matched))


def _fan_out_bursts(events: list[Event], case: Case | None) -> tuple[list[Event], set[str]]:
    by_account: dict[str, list[Event]] = defaultdict(list)
    for e in events:
        if e.kind != "transaction" or e.status != "COMPLETED":
            continue
        if e.channel == "PAYROLL":
            continue
        if case is not None:
            if case.account_kind(e.source) == "payroll":
                continue
            if case.is_settlement_transfer(e.source, e.target):
                continue
        by_account[e.source].append(e)

    span = timedelta(minutes=15)
    matched: list[Event] = []
    burst_accounts: set[str] = set()
    for account, group in by_account.items():
        ordered = sorted(group, key=lambda e: (e.ts, e.id))
        for i, first in enumerate(ordered):
            window = [e for e in ordered[i:] if e.ts <= first.ts + span]
            peers = {e.target for e in window}
            if len(peers) >= 3:
                burst_accounts.add(account)
                matched.extend(window)
    return list(dict.fromkeys(matched)), burst_accounts


def fan_group(events: list[Event], incoming: bool, case: Case | None = None) -> list[Event]:
    if not incoming:
        matched, _ = _fan_out_bursts(events, case)
        return matched

    _, fan_out_accounts = _fan_out_bursts(events, case)
    by_account: dict[str, list[Event]] = defaultdict(list)
    for e in events:
        if e.kind == "transaction" and e.status == "COMPLETED":
            by_account[e.target].append(e)

    span = timedelta(minutes=30)
    matched: list[Event] = []
    for account, group in by_account.items():
        if (
            case is not None
            and case.account_kind(account) == "merchant"
            and account not in fan_out_accounts
        ):
            continue
        ordered = sorted(group, key=lambda e: (e.ts, e.id))
        for i, first in enumerate(ordered):
            window = [e for e in ordered[i:] if e.ts <= first.ts + span]
            peers = {e.source for e in window}
            if len(peers) >= 4:
                matched.extend(window)
    return list(dict.fromkeys(matched))


def new_device(case: Case, events: list[Event]) -> list[Event]:
    devices_by_account: dict[str, list[Event]] = defaultdict(list)
    for e in case.events:
        if e.kind == "device_event":
            devices_by_account[e.source].append(e)

    txs_by_account: dict[str, list[Event]] = defaultdict(list)
    for e in events:
        if e.kind == "transaction" and e.status == "COMPLETED":
            txs_by_account[e.source].append(e)

    matched: list[Event] = []
    for login in events:
        if login.kind != "device_event":
            continue
        history = {
            e.target for e in devices_by_account[login.source] if e.ts < login.ts
        }
        if not history or login.target in history:
            continue
        subsequent = [
            tx
            for tx in txs_by_account[login.source]
            if login.ts < tx.ts <= login.ts + timedelta(minutes=30)
        ]
        if subsequent:
            matched.append(login)
            matched.extend(subsequent)
    return list(dict.fromkeys(matched))


def analyze(case: Case, plan: Plan) -> tuple[list[Event], list[Finding], bool, list[list[Event]]]:
    events = case.events_in_window(case.as_of - timedelta(hours=plan.window_hours), case.as_of)
    graph = transfers(events)
    findings: list[Finding] = []
    selected: list[Event] = []
    limited = False
    trace_paths: list[list[Event]] = []

    def add(rule: str, text: str, points: int, matches: list[Event]) -> None:
        if matches:
            findings.append(
                Finding(rule=rule, text=text, points=points, evidence_ids=[e.id for e in matches])
            )
            selected.extend(matches)

    if plan.intent == "trace_flow":
        trace_paths, limited = walk(graph, plan.root_account_id, plan.max_hops, False)
        traced = list(dict.fromkeys(event for path in trace_paths for event in path))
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
        required = (
            plan.root_account_id
            if plan.intent == "cycle" and plan.root_account_id != case.root
            else None
        )
        cycles, limited = find_cycles(graph, case.accounts(), case.root, required_account=required)
        add("cycle", "Giao dịch tạo vòng có thứ tự thời gian.", 20, cycles)
        if plan.intent == "case_summary":
            add(
                "shared_device",
                "Các tài khoản trong hồ sơ có cùng thiết bị.",
                25,
                shared_devices(events, case.accounts(), case),
            )
            incoming = fan_group(events, True, case)
            add("fan_in", "Ít nhất bốn nguồn gửi đến một tài khoản trong 30 phút.", 20, incoming)
            add(
                "fan_out",
                "Ít nhất ba đích nhận từ một tài khoản trong 15 phút.",
                5 if incoming else 20,
                fan_group(events, False, case),
            )
            add(
                "new_device",
                "Thiết bị lần đầu xuất hiện trước giao dịch đi trong 30 phút.",
                15,
                new_device(case, events),
            )
            selected.extend(events)
    return list(dict.fromkeys(selected)), findings, limited, trace_paths


@lru_cache(maxsize=256)
def _summary_metrics(case: Case) -> tuple[int, Literal["LOW", "MEDIUM", "HIGH"]]:
    _, findings, _, _ = analyze(case, Plan(intent="case_summary", root_account_id=case.root))
    score = min(100, sum(f.points for f in findings))
    severity: Literal["LOW", "MEDIUM", "HIGH"] = (
        "HIGH" if score >= 45 else "MEDIUM" if score >= 25 else "LOW"
    )
    return score, severity


def summary(case: Case) -> AlertSummary:
    score, severity = _summary_metrics(case)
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
    events, findings, limited, trace_paths = analyze(case, plan)
    finding_ids = {eid for f in findings for eid in f.evidence_ids}
    prioritized = [e for e in events if e.id in finding_ids] + [
        e for e in events if e.id not in finding_ids
    ]

    nodes: dict[str, Node] = {}
    if not prioritized or any(plan.root_account_id in (e.source, e.target) for e in prioritized):
        nodes[plan.root_account_id] = Node(
            id=plan.root_account_id, label=plan.root_account_id, kind="account"
        )
    kinds = {
        "transaction": ("TRANSFERRED_TO", "account"),
        "device_event": ("USED_DEVICE", "device"),
        "ip_event": ("CONNECTED_FROM_IP", "ip"),
    }
    edges: list[Edge] = []
    evidence = []
    for event in prioritized:
        if len(edges) >= 120 or len(nodes.keys() | {event.source, event.target}) > 60:
            limited = True
            continue
        edge_kind, target_kind = kinds[event.kind]
        for entity, kind in [(event.source, "account"), (event.target, target_kind)]:
            nodes.setdefault(entity, Node(id=entity, label=entity, kind=kind))
        edges.append(
            Edge(
                id=event.id,
                source=event.source,
                target=event.target,
                kind=edge_kind,
                evidence_ids=[event.id],
            )
        )
        evidence.append(event.evidence())

    if (
        edges
        and plan.root_account_id in nodes
        and not any(plan.root_account_id in (edge.source, edge.target) for edge in edges)
    ):
        del nodes[plan.root_account_id]

    ids = {e.id for e in evidence}
    findings = [f for f in findings if ids.issuperset(f.evidence_ids)]
    highlight = list(dict.fromkeys(eid for f in findings for eid in f.evidence_ids))
    graph = Graph(
        nodes=list(nodes.values()),
        edges=edges,
        highlight_edge_ids=highlight,
        truncated=limited,
    )
    return CaseView(
        snapshot_revision=revision,
        alert=summary(case),
        reported_context=case.context,
        graph=graph,
        findings=findings,
        evidence=sorted(evidence, key=lambda e: (e.ts, e.id)),
        scope_accounts=sorted(case.accounts()),
        trace_paths=[
            [event.id for event in path]
            for path in trace_paths
            if ids.issuperset(event.id for event in path)
        ],
    )
