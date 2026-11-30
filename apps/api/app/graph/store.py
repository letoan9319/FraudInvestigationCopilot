import json
import sqlite3
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Sequence
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from ..contracts import Evidence


@dataclass(frozen=True)
class Event:
    id: str
    kind: str
    source: str
    target: str
    ts: datetime
    amount: int | None = None
    status: str = "COMPLETED"
    channel: str = "TRANSFER"

    def evidence(self) -> Evidence:
        labels = {
            "transaction": "Chuyển tiền",
            "device_event": "Sử dụng thiết bị",
            "ip_event": "Truy cập từ IP",
        }
        return Evidence(
            id=self.id,
            kind=self.kind,
            label=labels[self.kind],
            ts=self.ts,
            entity_ids=[self.source, self.target],
            amount_vnd=self.amount,
        )


@lru_cache(maxsize=256)
def _indexed_events(events: tuple[Event, ...]) -> tuple[tuple[Event, ...], tuple[datetime, ...]]:
    is_sorted = all(
        (events[i].ts, events[i].id) <= (events[i + 1].ts, events[i + 1].id)
        for i in range(len(events) - 1)
    )
    ordered = events if is_sorted else tuple(sorted(events, key=lambda e: (e.ts, e.id)))
    return ordered, tuple(e.ts for e in ordered)


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    root: str
    context: str
    as_of: datetime
    events: tuple[Event, ...]
    origin: str = "seed"
    account_kinds: tuple[tuple[str, str], ...] = ()
    merchant_pairs: tuple[tuple[str, str], ...] = ()
    scoped_accounts: tuple[str, ...] = ()
    records_ingestion: bool = False

    def accounts(self) -> set[str]:
        return {
            self.root,
            *self.scoped_accounts,
            *(e.source for e in self.events),
            *(e.target for e in self.events if e.kind == "transaction"),
        }

    def account_kind(self, account_id: str) -> str:
        for acc, kind in self.account_kinds:
            if acc == account_id:
                return kind
        return "personal"

    def is_merchant_settlement_pair(self, accounts: set[str] | frozenset[str]) -> bool:
        if len(accounts) != 2:
            return False
        return any({merchant, settlement} == accounts for merchant, settlement in self.merchant_pairs)

    def is_settlement_transfer(self, source: str, target: str) -> bool:
        return (source, target) in self.merchant_pairs

    def events_in_window(self, start: datetime, end: datetime) -> list[Event]:
        ordered, timestamps = _indexed_events(self.events)
        lo = bisect_left(timestamps, start)
        hi = bisect_right(timestamps, end)
        return list(ordered[lo:hi])


def assemble_cases(
    accounts: Iterable[Sequence],
    merchants: Iterable[Sequence],
    scope: Iterable[Sequence],
    alerts: Iterable[Sequence],
    events: Iterable[Sequence],
    *,
    records_ingestion: bool = False,
) -> dict[str, Case]:
    groups: dict[str, list[Event]] = defaultdict(list)
    scoped_by_alert: dict[str, list[str]] = defaultdict(list)
    account_kinds_map = dict(accounts)
    merchant_pairs = sorted(tuple(row) for row in merchants)
    for cid, account_id in scope:
        scoped_by_alert[cid].append(account_id)
    for kind, eid, cid, source, target, ts, amount, status, channel in events:
        if cid is not None:
            groups[cid].append(Event(eid, kind, source, target, datetime.fromisoformat(ts), amount, status, channel))

    cases = {}
    for cid, title, root, context, ts, alert_kind in alerts:
        ordered = tuple(sorted(groups[cid], key=lambda e: (e.ts, e.id)))
        scoped = tuple(sorted(scoped_by_alert[cid]))
        case = Case(cid, title, root, context, datetime.fromisoformat(ts), ordered,
                    scoped_accounts=scoped, records_ingestion=records_ingestion)
        case_accounts = case.accounts()
        cases[cid] = replace(
            case,
            origin="control" if alert_kind == "control" else "seed",
            account_kinds=tuple(
                (acc, account_kinds_map[acc])
                for acc in sorted(case_accounts)
                if acc in account_kinds_map and account_kinds_map[acc] != "personal"
            ),
            merchant_pairs=tuple(pair for pair in merchant_pairs if case_accounts.intersection(pair)),
        )
    return cases


def load_seed(path: Path) -> tuple[str, dict[str, Case]]:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        manifest = json.loads(db.execute("SELECT manifest FROM metadata").fetchone()[0])
        accounts = db.execute("SELECT id, account_kind FROM accounts")
        merchants = db.execute("SELECT account_id, settlement_account_id FROM merchants")
        scope = db.execute("SELECT alert_id, account_id FROM alert_accounts")
        alerts = db.execute("SELECT id, title, root_account_id, reported_context, as_of, kind FROM alerts ORDER BY id")
        queries = []
        for table, kind, columns, ts in (
            ("transactions", "transaction", "from_account_id, to_account_id", "ts_utc"),
            ("device_events", "device_event", "account_id, device_id", "seen_at"),
            ("ip_events", "ip_event", "account_id, ip_id", "seen_at"),
        ):
            amounts = "amount_vnd, status, channel" if kind == "transaction" else "NULL, 'COMPLETED', 'TRANSFER'"
            visible = (
                f"JOIN alerts AS c ON c.id = e.alert_id WHERE julianday(e.{ts}) <= julianday(c.as_of) "
                "AND julianday(e.recorded_at) <= julianday(c.as_of)"
                if manifest.get("records_ingestion") else "WHERE e.alert_id IS NOT NULL"
            )
            queries.append(
                f"SELECT '{kind}', e.id, e.alert_id, {columns}, e.{ts}, {amounts} FROM {table} AS e {visible}"
            )
        events = db.execute(" UNION ALL ".join(queries))
        cases = assemble_cases(accounts, merchants, scope, alerts, events,
                               records_ingestion=manifest.get("records_ingestion", False))
    return f"{manifest['version']}-{manifest['sha256'][:12]}", cases
