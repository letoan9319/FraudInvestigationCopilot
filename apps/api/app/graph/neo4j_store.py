"""Read the active, versioned MoMo graph snapshot from Neo4j."""

import os
from collections.abc import Iterator
from contextlib import contextmanager

from neo4j import Driver, GraphDatabase, ManagedTransaction

from .store import Case, assemble_cases

EVENT_TYPES = (
    ("TRANSFERRED_TO", "transaction"),
    ("USED_DEVICE", "device_event"),
    ("CONNECTED_FROM_IP", "ip_event"),
)


@contextmanager
def graph_connection() -> Iterator[tuple[Driver, str]]:
    uri = os.getenv("NEO4J_URI")
    password = os.getenv("NEO4J_PASSWORD")
    if not uri or not password:
        raise ValueError("NEO4J_URI and NEO4J_PASSWORD are required")
    with GraphDatabase.driver(
        uri,
        auth=(os.getenv("NEO4J_USERNAME", "neo4j"), password),
        connection_timeout=5,
        max_transaction_retry_time=5,
    ) as driver:
        yield driver, os.getenv("NEO4J_DATABASE", "neo4j")


def _read_snapshot(tx: ManagedTransaction) -> tuple[str, dict[str, Case]]:
    active = tx.run(
        "MATCH (:MomoGraph {id: 'active'})-[:SERVES]->(d:MomoDataset) "
        "RETURN d.digest AS digest, d.version AS version, "
        "coalesce(properties(d)['records_ingestion'], false) AS records_ingestion"
    ).single(strict=True)
    params = {"digest": active["digest"]}

    accounts = tx.run(
        "MATCH (a:MomoAccount {dataset: $digest}) RETURN a.id, a.kind", params
    ).values()
    merchants = tx.run(
        "MATCH (merchant:MomoAccount {dataset: $digest})<-[:BELONGS_TO_ACCOUNT]-"
        "(:MomoMerchant {dataset: $digest})-[:SETTLES_TO]->(settlement:MomoAccount {dataset: $digest}) "
        "RETURN merchant.id, settlement.id ORDER BY merchant.id, settlement.id", params
    ).values()
    scope = tx.run(
        "MATCH (c:MomoCase {dataset: $digest})-[:SCOPES]->(a:MomoAccount {dataset: $digest}) "
        "RETURN c.id, a.id", params
    ).values()
    alerts = tx.run(
        "MATCH (c:MomoCase {dataset: $digest})-[:ROOT_ACCOUNT]->(a:MomoAccount {dataset: $digest}) "
        "RETURN c.id, c.title, a.id, c.reported_context, toString(c.as_of), c.kind ORDER BY c.id", params
    ).values()

    events = []
    snapshot_filter = (
        "MATCH (c:MomoCase {dataset: $digest, id: r.alert_id}) "
        "WHERE r.ts <= c.as_of AND r.recorded_at <= c.as_of "
        if active["records_ingestion"] else ""
    )
    for relationship, kind in EVENT_TYPES:
        # The relationship names are module constants, and all data values are parameterized.
        rows = tx.run(
            f"MATCH (a)-[r:{relationship} {{dataset: $digest}}]->(b) WHERE r.alert_id IS NOT NULL {snapshot_filter}"
            "RETURN r.id, r.alert_id, a.id, b.id, toString(r.ts), r.amount_vnd, r.status, r.channel", params
        ).values()
        events.extend(
            (kind, eid, cid, source, target, ts, amount, status or "COMPLETED", channel or "TRANSFER")
            for eid, cid, source, target, ts, amount, status, channel in rows
        )
    version = f"{active['version']}-{active['digest'][:12]}"
    return version, assemble_cases(accounts, merchants, scope, alerts, events,
                                   records_ingestion=active["records_ingestion"])


def load_neo4j_seed() -> tuple[str, dict[str, Case]]:
    with graph_connection() as (driver, database), driver.session(database=database) as session:
        return session.execute_read(_read_snapshot)
