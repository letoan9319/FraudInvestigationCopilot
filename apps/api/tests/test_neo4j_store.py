import os
from pathlib import Path

import pytest
from apps.api.app.graph.neo4j_store import graph_connection, load_neo4j_seed
from apps.api.app.graph.store import load_seed
from scripts.load_neo4j import import_ledger
from scripts.seed_business_demo import build_business_demo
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


@pytest.mark.skipif(os.getenv("MOMO_TEST_NEO4J") != "1", reason="Requires an isolated Neo4j test instance")
def test_business_snapshot_hides_late_events_and_keeps_linked_history(tmp_path: Path):
    dataset = tmp_path / "business.sqlite"
    manifest = build_business_demo(dataset)
    import_ledger(dataset)
    assert import_ledger(dataset) == (manifest, False)
    version, cases = load_neo4j_seed()
    assert (version, cases) == load_seed(dataset)
    assert {cases[key].origin for key in ("B01", "B02")} == {"seed"}
    assert {cases[key].origin for key in ("BC01", "BC02")} == {"control"}
    assert {"LP01", "LP02", "LP03", "LP04", "LP06", "LB-D1"} <= {e.id for e in cases["B01"].events}
    assert {"RF01", "RF02", "RF03", "RF04"} <= {e.id for e in cases["B02"].events}
    hidden = {"LP-LATE", "RF-LATE", "RF-FUTURE", "LB-DLATE", "RB-IPLATE"}
    assert not hidden.intersection(e.id for case in cases.values() for e in case.events)

    with graph_connection() as (driver, database):
        records, _, _ = driver.execute_query(
            "MATCH ()-[r {dataset: $digest}]->() WHERE r.id IN $ids "
            "MATCH (c:MomoCase {dataset: $digest, id: r.alert_id}) "
            "RETURN r.id AS id, r.ts <= c.as_of AS occurred, r.recorded_at > c.as_of AS recorded_late",
            digest=manifest["sha256"], ids=sorted(hidden), database_=database,
        )
    assert {row["id"] for row in records} == hidden
    assert all(row["recorded_late"] for row in records)
    assert {row["id"] for row in records if not row["occurred"]} == {"RF-FUTURE"}
