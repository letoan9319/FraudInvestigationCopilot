import os
from pathlib import Path

import pytest
from apps.api.app.graph.neo4j_store import graph_connection, load_neo4j_seed
from apps.api.app.graph.store import load_seed
from scripts.load_neo4j import import_ledger
from scripts.seed_demo import build


@pytest.mark.skipif(os.getenv("MOMO_TEST_NEO4J") != "1", reason="Requires an isolated Neo4j test instance")
def test_neo4j_preserves_case_evidence_and_imports_background_ledger(tmp_path: Path):
    dataset = tmp_path / "demo.sqlite"
    manifest = build(dataset)
    expected = load_seed(dataset)
    first, _ = import_ledger(dataset)
    second, imported_again = import_ledger(dataset)
    assert manifest == first == second
    assert not imported_again
    assert load_neo4j_seed() == expected
    assert list(load_neo4j_seed()[1]) == list(expected[1])

    with graph_connection() as (driver, database):
        records, _, _ = driver.execute_query(
            "MATCH ()-[r:TRANSFERRED_TO {dataset: $digest}]->() "
            "RETURN count(r) AS count, count(DISTINCT r.id) AS ids, count(r.alert_id) AS case_events",
            digest=manifest["sha256"], database_=database,
        )
    assert records[0]["count"] == records[0]["ids"] == 3200
    assert 0 < records[0]["case_events"] < 200
