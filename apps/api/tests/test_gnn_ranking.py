import json

import pytest
from apps.api.app.graph.ranking import load_ranking
from scripts.gnn_cases import EXPECTED_SIZES, generate, neighborhood


def test_experimental_split_and_graph_use_only_available_data():
    splits = generate(seed=20261130)
    assert {name: len(rows) for name, rows in splits.items()} == EXPECTED_SIZES
    families = [{example.family for example in rows} for rows in splits.values()]
    assert sum(map(len, families)) == len(set.union(*families))
    assert max(row.case.as_of for row in splits["train"]) < min(row.case.as_of for row in splits["validation"])
    assert max(row.case.as_of for row in splits["validation"]) < min(row.case.as_of for row in splits["test"])
    row = splits["test"][0]
    nodes, events = neighborhood(row.case)
    assert row.case.root in nodes
    assert any(event.ts > row.case.as_of for event in row.case.events)
    assert all(event.ts <= row.case.as_of for event in events)


@pytest.mark.parametrize("version, ids, score", [
    ("snapshot-1", {"A01"}, 0.25),
    ("snapshot-2", {"A01"}, 0.25),
    ("snapshot-1", {"A01", "A02"}, 0.25),
    ("snapshot-1", {"A01"}, float("nan")),
])
def test_gnn_artifact_fails_closed_for_incompatible_snapshot(tmp_path, version, ids, score):
    path = tmp_path / "scores.json"
    path.write_text(json.dumps({
        "dataset_version": "snapshot-1", "model_version": "test-model", "scores": {"A01": score},
    }), encoding="utf-8")
    if version == "snapshot-1" and ids == {"A01"} and score == 0.25:
        assert load_ranking(path, version, ids).scores == {"A01": 0.25}
    else:
        with pytest.raises(ValueError):
            load_ranking(path, version, ids)


@pytest.mark.parametrize(("scores", "eligible", "valid"), [
    ({"B01": 0.9, "B02": 0.3}, {"B01", "B02"}, True),
    ({"B01": 0.9}, {"B01", "B02"}, False),
    ({"A01": 0.9, "B02": 0.3}, {"B01", "B02"}, False),
    ({"BC01": 0.9, "B02": 0.3}, {"B01", "B02"}, False),
    ({}, set(), False),
])
def test_scoped_ranking_requires_exactly_the_eligible_alerts(tmp_path, scores, eligible, valid):
    path = tmp_path / "scores.json"
    path.write_text(json.dumps({
        "dataset_version": "snapshot-1", "model_version": "test-model", "scope": "payroll_refund",
        "scores": scores,
    }), encoding="utf-8")
    ids = {"A01", "B01", "B02"}
    if valid:
        ranking = load_ranking(path, "snapshot-1", ids, business_alert_ids=eligible)
        assert ranking.scope == "payroll_refund" and ranking.scores == scores
    else:
        with pytest.raises(ValueError):
            load_ranking(path, "snapshot-1", ids, business_alert_ids=eligible)
