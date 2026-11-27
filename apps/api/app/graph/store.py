import json
import sqlite3
from bisect import bisect_left, bisect_right
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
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


def load_seed(path: Path) -> tuple[str, dict[str, Case]]:
    groups: dict[str, list[Event]] = defaultdict(list)
    scoped_by_alert: dict[str, list[str]] = defaultdict(list)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        manifest = json.loads(db.execute("SELECT manifest FROM metadata").fetchone()[0])
        account_kinds_map = {
            acc_id: acc_kind
            for acc_id, acc_kind in db.execute("SELECT id, account_kind FROM accounts")
        }
        all_merchant_pairs = tuple(
            sorted(
                db.execute(
                    "SELECT account_id, settlement_account_id FROM merchants ORDER BY id"
                ).fetchall()
            )
        )
        for alert_id, acc_id in db.execute(
            "SELECT alert_id, account_id FROM alert_accounts ORDER BY alert_id, account_id"
        ):
            scoped_by_alert[alert_id].append(acc_id)

        for eid, cid, source, target, amount, ts, status, channel in db.execute(
            "SELECT id, alert_id, from_account_id, to_account_id, amount_vnd, ts_utc, status, channel "
            "FROM transactions"
        ):
            if cid is not None:
                groups[cid].append(
                    Event(
                        eid,
                        "transaction",
                        source,
                        target,
                        datetime.fromisoformat(ts),
                        amount,
                        status,
                        channel,
                    )
                )
        for table, kind in (("device_events", "device_event"), ("ip_events", "ip_event")):
            for eid, cid, source, target, ts in db.execute(
                f"SELECT id, alert_id, account_id, {'device_id' if kind == 'device_event' else 'ip_id'}, seen_at "
                f"FROM {table}"
            ):
                if cid is not None:
                    groups[cid].append(
                        Event(eid, kind, source, target, datetime.fromisoformat(ts))
                    )

        cases: dict[str, Case] = {}
        for cid, title, root, context, ts, alert_kind in db.execute(
            "SELECT id, title, root_account_id, reported_context, as_of, kind FROM alerts ORDER BY id"
        ):
            ordered_events = tuple(sorted(groups[cid], key=lambda e: (e.ts, e.id)))
            case_accounts = {
                root,
                *scoped_by_alert[cid],
                *(e.source for e in ordered_events),
                *(e.target for e in ordered_events if e.kind == "transaction"),
            }
            case_kinds = tuple(
                (acc, account_kinds_map[acc])
                for acc in sorted(case_accounts)
                if acc in account_kinds_map and account_kinds_map[acc] != "personal"
            )
            case_merchant_pairs = tuple(
                (merchant, settlement)
                for merchant, settlement in all_merchant_pairs
                if merchant in case_accounts or settlement in case_accounts
            )
            origin = "control" if alert_kind == "control" else "seed"
            cases[cid] = Case(
                cid,
                title,
                root,
                context,
                datetime.fromisoformat(ts),
                ordered_events,
                origin=origin,
                account_kinds=case_kinds,
                merchant_pairs=case_merchant_pairs,
                scoped_accounts=tuple(sorted(scoped_by_alert[cid])),
            )
    return f"{manifest['version']}-{manifest['sha256'][:12]}", cases
