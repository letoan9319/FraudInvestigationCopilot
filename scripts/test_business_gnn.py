from datetime import UTC, datetime, timedelta

import pytest
import torch
from torch_geometric.loader import DataLoader

from apps.api.app.graph.store import Case, Event
from scripts.benchmark_business_gnn import FULL_WIDTH, LedgerSAGE
from scripts.gnn_cases import neighborhood
from scripts.payroll_refund_cases import generate_business_split
from scripts.payroll_refund_features import business_context, ledger_inputs


@pytest.mark.parametrize("purchase_channel", ["PURCHASE", "POS", "QR"])
def test_refund_budget_respects_payer_and_earlier_purchases(purchase_channel):
    t0 = datetime(2025, 4, 1, tzinfo=UTC)

    def tx(key, source, target, age, value, channel, status="COMPLETED"):
        return Event(key, "transaction", source, target, t0 - timedelta(minutes=age), value, status, channel)

    events = (
        tx("old", "buyer", "issuer", 260, 100, purchase_channel),
        tx("0-same-time", "buyer", "issuer", 70, 500, purchase_channel),
        tx("other", "other", "issuer", 145, 900, purchase_channel),
        tx("outside", "buyer", "someone-else", 110, 800, purchase_channel),
        tx("backwards", "issuer", "buyer", 110, 800, purchase_channel),
        tx("self", "issuer", "issuer", 120, 800, purchase_channel),
        tx("ignored-failed", "buyer", "issuer", 100, 800, purchase_channel, "FAILED"),
        tx("ignored-settlement", "buyer", "issuer", 95, 800, "SETTLEMENT"),
        tx("refund-a", "issuer", "buyer", 90, 60, "REFUND"),
        tx("refund-b", "issuer", "buyer", 70, 70, "REFUND"),
        tx("bad", "issuer", "buyer", 50, 600, "REFUND", "FAILED"),
        tx("next", "buyer", "sink", 40, 45, "TRANSFER"),
        tx("future", "issuer", "buyer", -30, 300, "REFUND"),
        tx("month", "issuer", "employee", 20000, 100, "PAYROLL"),
        tx("month-again", "issuer", "employee", 144, 120, "PAYROLL"),
        tx("historical-route", "employee", "bank", 19980, 100, "TRANSFER"),
        tx("repeat-route", "employee", "bank", 80, 70, "TRANSFER"),
    )
    case = Case("b", "", "issuer", "", t0, events)
    _, observed = neighborhood(case)
    features, destinations = business_context(case, observed)
    assert features["buyer"][6] == pytest.approx(30 / 130)
    assert features["employee"][4:6] == [1, 1.2]
    assert features["employee"][10] == 0
    assert destinations == {"bank": {"employee"}, "sink": {"buyer"}}


def test_business_simulation_hides_unavailable_events_and_exercises_both_channels():
    examples = generate_business_split("train")
    assert len(examples) == 1280
    channels = {event.channel for row in examples for event in row.case.events if event.kind == "transaction"}
    assert {"PAYROLL", "REFUND", "PURCHASE", "TRANSFER"} <= channels
    assert {row.control for row in examples} == {None, "payroll", "refund"}
    assert all(event.ts <= row.case.as_of and not event.target.endswith("-arrived-late")
               for row in examples for event in row.case.events)


def test_business_graph_handles_historical_context_and_empty_current_batch():
    row = generate_business_split("train")[0]
    empty = Case("empty", "", row.case.root, "", row.case.as_of, ())
    first = ledger_inputs(row.case)[2]
    second = ledger_inputs(empty)[2]
    assert first["account"].x.size(1) == second["account"].x.size(1) == FULL_WIDTH
    batch = next(iter(DataLoader([second, first, second], batch_size=3)))
    with torch.inference_mode():
        scores = LedgerSAGE().eval()(batch)
    assert scores.shape == (3,)
    assert scores.isfinite().all()
    assert torch.isclose(scores[0], scores[2])
