from datetime import UTC, datetime, timedelta

import torch
from torch_geometric.loader import DataLoader

from apps.api.app.graph.store import Case, Event
from scripts.benchmark_gnn import RELATIONS, model_input, reverse
from scripts.benchmark_temporal_gnn import TemporalCaseGNN, tabular_features


def test_temporal_edges_are_aligned_and_stop_at_as_of():
    now = datetime(2026, 8, 1, tzinfo=UTC)
    case = Case("example", "", "root", "", now, (
        Event("future", "transaction", "root", "c", now + timedelta(minutes=1), 100_000),
        Event("recent", "transaction", "root", "b", now - timedelta(minutes=10), 200_000, "FAILED", "REFUND"),
        Event("older", "transaction", "root", "a", now - timedelta(minutes=70), 100_000),
    ))
    graph, _ = model_input(case, edge_features=True)
    relation = RELATIONS["transaction"]
    forward = graph[relation]
    backward = graph[reverse(relation)]
    assert forward.edge_index.tolist() == [[2, 2], [0, 1]]
    assert torch.equal(forward.edge_index.flip(0), backward.edge_index)
    assert torch.equal(forward.edge_attr, backward.edge_attr)
    older, recent = forward.edge_attr
    assert older[0] > recent[0]
    assert older[1:3].tolist() == [0, 0]
    assert recent[1:3].tolist() == [1, 1]
    assert older[3] < recent[3]
    assert older[4:8].tolist() == [1, 1, 0, 0]
    assert recent[4:8].tolist() == [0, 0, 0, 1]

    old_graph, _ = model_input(case)
    assert old_graph[relation].edge_index.size(1) == 1
    assert "edge_attr" not in old_graph[relation]


def test_model_batches_cases_with_missing_relations_and_uses_edge_attributes():
    now = datetime(2026, 8, 1, tzinfo=UTC)
    empty = Case("empty", "", "root", "", now, ())
    active = Case("active", "", "root", "", now, (
        Event("tx", "transaction", "root", "recipient", now, 100_000),
    ))
    graphs = [model_input(case, edge_features=True)[0] for case in (empty, active)]
    assert len(tabular_features(graphs[0])) == len(tabular_features(graphs[1]))
    batch = next(iter(DataLoader(graphs, batch_size=2)))
    torch.manual_seed(0)
    model = TemporalCaseGNN(batch.case_features.size(1)).eval()
    with torch.inference_mode():
        scores = model(batch)
        assert scores.shape == (2,)
        assert torch.isfinite(scores).all()
        batch[RELATIONS["transaction"]].edge_attr.zero_()
        changed = model(batch)
        assert torch.isclose(scores[0], changed[0])
        assert not torch.isclose(scores[1], changed[1])
