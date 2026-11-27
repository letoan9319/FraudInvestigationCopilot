import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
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


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    root: str
    context: str
    as_of: datetime
    events: tuple[Event, ...]
    origin: str = "seed"

    def accounts(self) -> set[str]:
        return {
            self.root,
            *(e.source for e in self.events),
            *(e.target for e in self.events if e.kind == "transaction"),
        }


def load_seed(path: Path) -> tuple[str, dict[str, Case]]:
    groups = defaultdict(list)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        manifest = json.loads(db.execute("SELECT manifest FROM metadata").fetchone()[0])
        for eid, cid, source, target, amount, ts, status, channel in db.execute("SELECT * FROM transactions"):
            groups[cid].append(
                Event(eid, "transaction", source, target, datetime.fromisoformat(ts), amount, status, channel)
            )
        for table, kind in (("device_events", "device_event"), ("ip_events", "ip_event")):
            for eid, cid, source, target, ts in db.execute(f"SELECT * FROM {table}"):
                groups[cid].append(Event(eid, kind, source, target, datetime.fromisoformat(ts)))
        cases = {
            cid: Case(
                cid,
                title,
                root,
                context,
                datetime.fromisoformat(ts),
                tuple(sorted(groups[cid], key=lambda e: (e.ts, e.id))),
            )
            for cid, title, root, context, ts in db.execute("SELECT * FROM alerts ORDER BY id")
        }
    return f"{manifest['version']}-{manifest['sha256'][:12]}", cases
