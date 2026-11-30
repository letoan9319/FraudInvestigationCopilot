"""Point-in-time cohort, refund-budget and continuation features for business ledgers."""

from bisect import bisect_left
from collections import defaultdict
from datetime import timedelta
from math import log1p
from statistics import mean

import torch

from apps.api.app.graph.business_scope import PURCHASE_CHANNELS
from apps.api.app.graph.store import Case
from scripts.forwarding_features import inputs
from scripts.gnn_cases import neighborhood

PAYMENT_CHANNELS = ("PAYROLL", "REFUND")
LEDGER_WIDTH = 14


def business_context(case: Case, observed):
    cutoff = case.as_of - timedelta(hours=24)
    history = case.events_in_window(case.as_of - timedelta(days=35), case.as_of)
    payroll_history = defaultdict(list)
    routing_history = defaultdict(set)
    purchase_budget = defaultdict(int)
    active_payouts = defaultdict(list)
    refund_exposure = defaultdict(int)
    completed = sorted(
        (row for row in history if row.kind == "transaction" and row.status == "COMPLETED"),
        key=lambda row: (row.ts, row.channel in PURCHASE_CHANNELS, row.id),
    )
    for event in completed:
        if event.channel == "TRANSFER" and event.ts < cutoff:
            routing_history[event.source].add(event.target)
        if event.target == case.root and event.source != case.root and event.channel in PURCHASE_CHANNELS:
            purchase_budget[event.source] += event.amount or 0
        if event.source != case.root or event.channel not in PAYMENT_CHANNELS or event.target == case.root:
            continue
        if event.channel == "PAYROLL" and event.ts < cutoff:
            payroll_history[event.target].append(event.amount or 0)
        if event.channel == "REFUND":
            # Check against visible earlier payer debits, without an order identifier.
            paid = event.amount or 0
            amount = min(paid, max(purchase_budget[event.target], 0))
            purchase_budget[event.target] -= amount
            if event.ts >= cutoff:
                refund_exposure[event.target] += paid - amount
        if event.ts >= cutoff:
            active_payouts[event.target].append(event)

    by_recipient = defaultdict(list)
    destination_users = defaultdict(set)
    device_users = defaultdict(set)
    devices = defaultdict(set)
    payout_times = {node: [e.ts for e in payouts] for node, payouts in active_payouts.items()}
    for event in observed:
        if event.kind == "device_event":
            device_users[event.target].add(event.source)
            devices[event.source].add(event.target)
        if (event.kind != "transaction" or event.channel != "TRANSFER" or event.status != "COMPLETED"
                or event.source not in payout_times or event.target == case.root):
            continue
        position = bisect_left(payout_times[event.source], event.ts) - 1
        if position >= 0:
            payment = active_payouts[event.source][position]
            delay = (event.ts - payment.ts).total_seconds() / 60
            by_recipient[event.source].append((event.target, delay))
            destination_users[event.target].add(event.source)

    by_node = {}
    for node, payouts in active_payouts.items():
        payroll = [e for e in payouts if e.channel == "PAYROLL"]
        refunds = [e for e in payouts if e.channel == "REFUND"]
        historical = payroll_history[node]
        downstream = by_recipient[node]
        target_count = max((len(destination_users[dest]) for dest, _ in downstream), default=0)
        device_count = max((len(device_users[device]) for device in devices[node]), default=0)
        monthly_ratio = (
            min(3.0, sum(event.amount or 0 for event in payroll) / max(mean(historical), 1)) if historical else 0
        )
        by_node[node] = [
            float(bool(payroll)), float(bool(refunds)),
            log1p(len(payroll)), log1p(len(refunds)),
            float(bool(historical)), monthly_ratio,
            refund_exposure[node] / max(sum(event.amount or 0 for event in refunds), 1),
            float(bool(downstream)),
            log1p(min((delay for _, delay in downstream), default=0)) / log1p(1440),
            sum(delay <= 20 for _, delay in downstream) / max(len(downstream), 1),
            sum(dest not in routing_history[node] for dest, _ in downstream) / max(len(downstream), 1),
            log1p(target_count), log1p(device_count),
            float(bool(historical) and any(dest not in routing_history[node] for dest, _ in downstream)),
        ]
    return by_node, destination_users


def ledger_inputs(case: Case):
    base, _, prior_graph, table, delays = inputs(case)
    nodes, events = neighborhood(case)
    context, destinations = business_context(case, events)
    account_ids = sorted(nodes - {event.target for event in events if event.kind != "transaction"})
    extra = [context.get(node, [0.0] * LEDGER_WIDTH) for node in account_ids]
    augmented = prior_graph.clone()
    augmented["account"].is_current_beneficiary = torch.tensor([node in context for node in account_ids])
    augmented["account"].is_continuation = torch.tensor([node in destinations for node in account_ids])
    for kind in augmented.node_types:
        vector = (torch.tensor(extra, dtype=torch.float32) if kind == "account"
                  else torch.zeros((augmented[kind].num_nodes, LEDGER_WIDTH)))
        augmented[kind].x = torch.cat((augmented[kind].x, vector), dim=1)

    # Give the tabular comparators the same case histories and stratified summaries.
    summaries = []
    for group in (list(context.values()), [row for row in context.values() if row[0]],
                  [row for row in context.values() if row[1]]):
        summaries.append(len(group))
        for index in range(LEDGER_WIDTH):
            column = [row[index] for row in group]
            summaries.extend((mean(column) if column else 0.0, max(column, default=0.0)))
    return base, prior_graph, augmented, [*table, *delays], [*table, *delays, *summaries]
