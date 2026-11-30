"""Import the generated SQLite ledger into a versioned MoMo Neo4j graph."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from neo4j import ManagedTransaction

from apps.api.app.graph.neo4j_store import EVENT_TYPES, graph_connection
from scripts.seed_demo import DATA

# Labels and relationship types are fixed Cypher identifiers.
NODE_TABLES = {
    "accounts": ("MomoAccount", "n.kind = row.account_kind, n.display_label = row.display_label"),
    "merchants": ("MomoMerchant", "n.category = row.category"),
    "devices": ("MomoDevice", ""),
    "ips": ("MomoIP", ""),
    "alerts": (
        "MomoCase",
        (
            "n.title = row.title, n.kind = row.kind, "
            "n.reported_context = row.reported_context, n.as_of = datetime(row.as_of)"
        ),
    ),
}
EVENT_TABLES = (
    ("transactions", "MomoAccount", "from_account_id", "to_account_id", "ts_utc"),
    ("device_events", "MomoDevice", "account_id", "device_id", "seen_at"),
    ("ip_events", "MomoIP", "account_id", "ip_id", "seen_at"),
)


def _import_snapshot(tx: ManagedTransaction, manifest: dict, tables: dict[str, list[dict]]) -> bool:
    digest = manifest["sha256"]
    records_ingestion = manifest.get("records_ingestion", False)
    # Serialize importers on the pointer so concurrent imports never duplicate data.
    tx.run(
        "MERGE (p:MomoGraph {id: 'active'}) SET p.revision = coalesce(p.revision, 0) + 1"
    ).consume()
    exists = tx.run(
        "MATCH (d:MomoDataset {digest: $digest}) RETURN d.digest", digest=digest
    ).single()
    if not exists:
        for table, (label, props) in NODE_TABLES.items():
            query = f"UNWIND $rows AS row CREATE (n:{label} {{dataset: $digest, id: row.id}})"
            if props:
                query += f" SET {props}"
            tx.run(query, rows=tables[table], digest=digest).consume()

        tx.run(
            "UNWIND $rows AS row "
            "MATCH (m:MomoMerchant {dataset: $digest, id: row.id}), "
            "(a:MomoAccount {dataset: $digest, id: row.account_id}), "
            "(s:MomoAccount {dataset: $digest, id: row.settlement_account_id}) "
            "CREATE (m)-[:BELONGS_TO_ACCOUNT]->(a), (m)-[:SETTLES_TO]->(s)",
            rows=tables["merchants"], digest=digest,
        ).consume()
        tx.run(
            "UNWIND $rows AS row "
            "MATCH (c:MomoCase {dataset: $digest, id: row.id}), "
            "(a:MomoAccount {dataset: $digest, id: row.root_account_id}) "
            "CREATE (c)-[:ROOT_ACCOUNT]->(a)", rows=tables["alerts"], digest=digest,
        ).consume()
        tx.run(
            "UNWIND $rows AS row "
            "MATCH (c:MomoCase {dataset: $digest, id: row.alert_id}), "
            "(a:MomoAccount {dataset: $digest, id: row.account_id}) "
            "CREATE (c)-[:SCOPES]->(a)", rows=tables["alert_accounts"], digest=digest,
        ).consume()

        for (table, target_label, source, target, timestamp), (relationship, _) in zip(
            EVENT_TABLES, EVENT_TYPES, strict=True
        ):
            properties = f"id: row.id, dataset: $digest, alert_id: row.alert_id, ts: datetime(row.{timestamp})"
            if records_ingestion:
                properties += ", recorded_at: datetime(row.recorded_at)"
            if table == "transactions":
                properties += ", amount_vnd: row.amount_vnd, status: row.status, channel: row.channel"
            result = tx.run(
                f"UNWIND $rows AS row MATCH (a:MomoAccount {{dataset: $digest, id: row.{source}}}), "
                f"(b:{target_label} {{dataset: $digest, id: row.{target}}}) "
                f"CREATE (a)-[:{relationship} {{{properties}}}]->(b)",
                rows=tables[table], digest=digest,
            ).consume()
            if result.counters.relationships_created != len(tables[table]):
                raise ValueError(f"Incomplete graph import for {table}")
        tx.run(
            "CREATE (:MomoDataset {digest: $digest, version: $version, seed: $seed, as_of: datetime($as_of), "
            "records_ingestion: $records_ingestion})",
            digest=digest, version=manifest["version"], seed=manifest["seed"], as_of=manifest["as_of"],
            records_ingestion=records_ingestion,
        ).consume()

    tx.run(
        "MATCH (p:MomoGraph {id: 'active'}), (d:MomoDataset {digest: $digest}) "
        "OPTIONAL MATCH (p)-[old:SERVES]->(:MomoDataset) "
        "DELETE old WITH DISTINCT p, d MERGE (p)-[:SERVES]->(d)", digest=digest,
    ).consume()
    return not exists


def import_ledger(path: Path) -> tuple[dict, bool]:
    tables = {}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("The input ledger contains invalid references")
        db.row_factory = sqlite3.Row
        manifest = json.loads(db.execute("SELECT manifest FROM metadata").fetchone()[0])
        for table in (*NODE_TABLES, "alert_accounts", *(item[0] for item in EVENT_TABLES)):
            tables[table] = [dict(row) for row in db.execute(f"SELECT * FROM {table}")]
    if manifest.get("records_ingestion"):
        for table, _, _, _, timestamp in EVENT_TABLES:
            for row in tables[table]:
                try:
                    occurred = datetime.fromisoformat(row[timestamp])
                    recorded = datetime.fromisoformat(row.get("recorded_at") or "")
                except ValueError as exc:
                    raise ValueError(f"Invalid ingestion time for {table}/{row['id']}") from exc
                if occurred.tzinfo is None or recorded.tzinfo is None or occurred > recorded:
                    raise ValueError(f"Invalid ingestion time for {table}/{row['id']}")
    with graph_connection() as (driver, database), driver.session(database=database) as session:
        for label in NODE_TABLES.values():
            session.run(
                f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label[0]}) REQUIRE (n.dataset, n.id) IS UNIQUE"
            ).consume()
        session.run("CREATE CONSTRAINT IF NOT EXISTS FOR (n:MomoGraph) REQUIRE n.id IS UNIQUE").consume()
        session.run("CREATE CONSTRAINT IF NOT EXISTS FOR (n:MomoDataset) REQUIRE n.digest IS UNIQUE").consume()
        imported = session.execute_write(_import_snapshot, manifest, tables)
    return manifest, imported


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=DATA / "demo.sqlite", type=Path)
    args = parser.parse_args()
    manifest, imported = import_ledger(args.dataset)
    print(json.dumps({"imported": imported, **manifest}, ensure_ascii=False))
