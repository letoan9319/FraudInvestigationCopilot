from datetime import UTC, datetime, timedelta

import torch
from torch_geometric.loader import DataLoader

from apps.api.app.graph.store import Case, Event
from scripts.benchmark_forwarding_gnn import RecipientSAGE
from scripts.forwarding_cases import generate_split
from scripts.forwarding_features import forwarding_pairs, inputs
from scripts.gnn_cases import neighborhood


def test_forwarding_uses_latest_strictly_earlier_payment_and_visible_events():
    anchor = datetime(2025, 1, 1, tzinfo=UTC)

    def tx(identifier, source, target, minute, amount, status="COMPLETED", channel="TRANSFER"):
        return Event(identifier, "transaction", source, target, anchor + timedelta(minutes=minute),
                     amount, status, channel)

    case = Case("example", "", "root", "", anchor, (
        tx("late", "hop", "sink", 1, 100),
        tx("in-old", "root", "hop", -30, 500),
        tx("in-latest", "root", "hop", -10, 200),
        tx("out", "hop", "sink", -10, 100),
        tx("out-2", "hop", "sink", -5, 100),
        tx("wrong-order", "hop", "sink", -40, 100),
        tx("failed", "hop", "sink", -6, 100, "FAILED"),
        tx("refund", "hop", "sink", -7, 100, channel="REFUND"),
    ))
    _, events = neighborhood(case)
    assert forwarding_pairs(case.root, events) == {"hop": [(20.0, 0.2), (5.0, 0.5)]}
    base, timing, targeted, table, timing_table = inputs(case)
    assert tuple(base["account"].x.shape) == (3, 8)
    assert tuple(timing["account"].x.shape) == (3, 14)
    assert timing["account"].x[0, 8] > 0  # Sorted account ids start with hop.
    assert not timing["account"].x[1:, 8:].any()
    assert targeted["account"].is_recipient.tolist() == [True, False, False]
    assert len(table) == 15
    assert len(timing_table) == 19


def test_training_queues_include_both_labels_and_drop_late_arrivals():
    rows = generate_split("train")
    assert len(rows) == 640
    assert {row.label for row in rows} == {0, 1}
    assert {event.status for row in rows for event in row.case.events} == {"COMPLETED", "FAILED", "PENDING"}
    assert {event.channel for row in rows for event in row.case.events} == {"TRANSFER", "REFUND", "PAYROLL"}
    assert all(event.ts <= row.case.as_of and not event.target.endswith("-recorded-late")
               for row in rows for event in row.case.events)


def test_recipient_readout_keeps_cases_without_recipients_in_batch():
    anchor = datetime(2025, 1, 1, tzinfo=UTC)
    empty = Case("empty", "", "root", "", anchor, ())
    simulated = generate_split("train")[0].case
    graphs = [inputs(case)[2] for case in (empty, simulated, empty)]
    batch = next(iter(DataLoader(graphs, batch_size=3)))
    model = RecipientSAGE().eval()
    with torch.inference_mode():
        scores = model(batch)
    assert scores.shape == (3,)
    assert scores.isfinite().all()
    assert torch.isclose(scores[0], scores[2])
