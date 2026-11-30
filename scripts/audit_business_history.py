"""Audit the active Neo4j snapshot's payroll/refund coverage without changing it."""

import json
from datetime import timedelta

from neo4j import ManagedTransaction

from apps.api.app.graph.neo4j_store import _read_snapshot, graph_connection

PAYOUT = ("PAYROLL", "REFUND")
PURCHASE = ("POS", "QR", "PURCHASE")


def _audit(tx: ManagedTransaction) -> dict:
    version, cases = _read_snapshot(tx)
    params = {"snapshot": version, "purchases": list(PURCHASE)}
    ledger = tx.run(
        "MATCH (d:MomoDataset) WHERE d.version + '-' + left(d.digest, 12) = $snapshot "
        "MATCH ()-[r:TRANSFERRED_TO {dataset: d.digest}]->() "
        "RETURN count(r) AS transactions, count(r['recorded_at']) AS with_recorded_at, "
        "count(CASE WHEN r.alert_id IS NULL THEN 1 END) AS background, "
        "count(CASE WHEN r.alert_id IS NULL AND r.status = 'COMPLETED' "
        "AND r.channel IN $purchases THEN 1 END) AS background_purchases, "
        "count(CASE WHEN r.alert_id IS NULL AND r.status = 'COMPLETED' "
        "AND r.channel = 'PAYROLL' THEN 1 END) AS background_payroll, "
        "toString(min(r.ts)) AS first_event, toString(max(r.ts)) AS last_event",
        **params,
    ).single(strict=True).data()
    root_history = tx.run(
        "MATCH (d:MomoDataset) WHERE d.version + '-' + left(d.digest, 12) = $snapshot "
        "MATCH (c:MomoCase {dataset: d.digest})-[:ROOT_ACCOUNT]->(root:MomoAccount {dataset: d.digest}) "
        "OPTIONAL MATCH (root)-[r:TRANSFERRED_TO {dataset: d.digest}]-(other:MomoAccount {dataset: d.digest}) "
        "WHERE r.alert_id IS NULL AND r.status = 'COMPLETED' "
        "AND r.ts >= c.as_of - duration({days: 35}) AND r.ts < c.as_of - duration({hours: 24}) "
        "RETURN c.id AS id, "
        "count(CASE WHEN startNode(r) = root AND other <> root AND r.channel = 'PAYROLL' THEN 1 END) "
        "AS prior_payroll, "
        "count(CASE WHEN endNode(r) = root AND other <> root AND r.channel IN $purchases THEN 1 END) "
        "AS prior_purchases",
        **params,
    ).data()
    background = {row["id"]: {key: row[key] for key in ("prior_payroll", "prior_purchases")} for row in root_history}
    rows = []
    for case in cases.values():
        cutoff = case.as_of - timedelta(hours=24)
        history_start = case.as_of - timedelta(days=35)
        events = [e for e in case.events_in_window(history_start, case.as_of)
                  if e.kind == "transaction" and e.status == "COMPLETED" and e.source != e.target]
        rows.append({
            "id": case.id, "kind": case.origin,
            "current_payouts": {
                channel: sum(e.ts >= cutoff and e.source == case.root and e.channel == channel for e in events)
                for channel in PAYOUT
            },
            "current_refunds_received": sum(
                e.ts >= cutoff and e.target == case.root and e.channel == "REFUND" for e in events
            ),
            "scoped_prior_payroll": sum(
                e.ts < cutoff and e.source == case.root and e.channel == "PAYROLL" for e in events
            ),
            "scoped_prior_purchases": sum(e.ts < cutoff and e.target == case.root and e.channel in PURCHASE
                                          for e in events),
            "background_prior_for_same_root": background[case.id],
        })
    return {"dataset_version": version, "ledger": ledger, "cases": rows}


def audit() -> dict:
    with graph_connection() as (driver, database), driver.session(database=database) as session:
        return session.execute_read(_audit)


if __name__ == "__main__":
    print(json.dumps(audit(), ensure_ascii=False, indent=2))
