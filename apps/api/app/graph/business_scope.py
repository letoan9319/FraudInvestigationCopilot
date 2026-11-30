"""Determine which point-in-time cases can use the payroll/refund ranker."""

from datetime import timedelta

from .store import Case, Event

PURCHASE_CHANNELS = frozenset(("PURCHASE", "POS", "QR"))


def linked_payouts(case: Case) -> list[Event]:
    if not case.records_ingestion:
        return []
    cutoff = case.as_of - timedelta(hours=24)
    completed = [
        event for event in case.events_in_window(case.as_of - timedelta(days=35), case.as_of)
        if event.kind == "transaction" and event.status == "COMPLETED" and event.source != event.target
    ]
    workers = {e.target for e in completed if e.ts < cutoff and e.source == case.root and e.channel == "PAYROLL"}
    buyers = {e.source for e in completed
              if e.ts < cutoff and e.target == case.root and e.channel in PURCHASE_CHANNELS}
    return [
        event for event in completed if event.ts >= cutoff and event.source == case.root
        and ((event.channel == "PAYROLL" and event.target in workers)
             or (event.channel == "REFUND" and event.target in buyers))
    ]
