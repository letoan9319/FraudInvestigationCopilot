"""Point-in-time features measuring activity after an account receives money."""

from bisect import bisect_left
from collections import defaultdict
from math import log1p

import torch

from apps.api.app.graph.store import Case, Event
from scripts.benchmark_gnn import model_input
from scripts.gnn_cases import neighborhood

DELAY_FEATURES = 6
CONTEXT_FEATURES = 3


def forwarding_pairs(root: str, events: list[Event]) -> dict[str, list[tuple[float, float]]]:
    """Match each eligible outgoing transfer to the latest strictly earlier root payment."""
    incoming = defaultdict(list)
    transfers = [event for event in events
                 if event.kind == "transaction" and event.status == "COMPLETED" and event.channel != "REFUND"]
    for event in transfers:
        if event.source == root and event.target != root:
            incoming[event.target].append(event)
    for payments in incoming.values():
        payments.sort(key=lambda event: (event.ts, event.id))
    timestamps = {node: [event.ts for event in payments] for node, payments in incoming.items()}
    pairs = defaultdict(list)
    for event in transfers:
        if event.source not in incoming or event.target == root:
            continue
        at = bisect_left(timestamps[event.source], event.ts) - 1
        if at < 0:
            continue
        received = incoming[event.source][at]
        delay = (event.ts - received.ts).total_seconds() / 60
        ratio = (event.amount or 0) / max(received.amount or 0, 1)
        pairs[event.source].append((delay, min(ratio, 2.0)))
    return pairs


def delay_features(pairs: list[tuple[float, float]]) -> list[float]:
    if not pairs:
        return [0.0] * DELAY_FEATURES
    delays, ratios = zip(*pairs, strict=True)
    count = len(delays)
    return [
        log1p(count), log1p(min(delays)) / log1p(1440),
        sum(log1p(delay) for delay in delays) / (count * log1p(1440)),
        sum(delay <= 15 for delay in delays) / count, sum(delay <= 60 for delay in delays) / count,
        sum(ratios) / count,
    ]


def inputs(case: Case):
    base, statistics = model_input(case)
    nodes, events = neighborhood(case)
    pairs = forwarding_pairs(case.root, events)
    payments = [event for event in events if event.kind == "transaction"]
    device_events = [event for event in events if event.kind == "device_event"]
    devices = defaultdict(set)
    for event in device_events:
        devices[event.target].add(event.source)
    shared_users = set().union(*(users for users in devices.values() if len(users) >= 2))
    tabular = [
        *statistics, len(payments),
        sum(event.status != "COMPLETED" for event in payments),
        sum(event.channel == "PAYROLL" for event in payments),
        sum(event.channel == "REFUND" for event in payments),
        len(shared_users),
    ]
    flat = [pair for values in pairs.values() for pair in values]
    shared = [pair for node, values in pairs.items() if node in shared_users for pair in values]
    other = [pair for node, values in pairs.items() if node not in shared_users for pair in values]
    tabular_delay = [*delay_features(flat), *delay_features(shared), *delay_features(other), len(pairs)]

    non_accounts = {event.target for event in events if event.kind != "transaction"}
    account_ids = sorted(nodes - non_accounts)
    temporal = base.clone()
    for kind in temporal.node_types:
        values = (
            torch.tensor([delay_features(pairs.get(node, [])) for node in account_ids], dtype=torch.float32)
            if kind == "account" else torch.zeros((temporal[kind].num_nodes, DELAY_FEATURES))
        )
        temporal[kind].x = torch.cat((temporal[kind].x, values), dim=1)

    targeted = temporal.clone()
    participants = {event.target for event in payments if event.source == case.root
                    and event.status == "COMPLETED" and event.channel != "REFUND"}
    fan_out = defaultdict(set)
    for event in payments:
        if event.status == "COMPLETED" and event.channel != "REFUND":
            fan_out[event.source].add(event.target)
    targeted["account"].is_recipient = torch.tensor([node in participants for node in account_ids])
    for kind in targeted.node_types:
        if kind == "account":
            values = torch.tensor([
                [float(node in participants), float(node in shared_users), log1p(len(fan_out[node]))]
                for node in account_ids
            ], dtype=torch.float32)
        else:
            values = torch.zeros((targeted[kind].num_nodes, CONTEXT_FEATURES))
        targeted[kind].x = torch.cat((targeted[kind].x, values), dim=1)
    return base, temporal, targeted, tabular, tabular_delay
