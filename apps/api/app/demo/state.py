import hashlib
import json
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from ..graph.store import Case, Event


@dataclass(frozen=True)
class Session:
    sid: str
    epoch: int = 0
    started: float | None = None

    @classmethod
    def create(cls):
        return cls(sid=uuid4().hex)

    def start(self, now: float):
        return replace(self, started=now) if self.started is None else self

    def reset(self):
        return replace(self, epoch=self.epoch + 1, started=None) if self.started is not None else self


class Timeline:
    def __init__(self, path: Path):
        self.batches = json.loads(path.read_text(encoding="utf-8"))

    def snapshot(self, session: Session, now: float, version: str, anchor: datetime):
        run = hashlib.sha256(f"{session.sid}-{session.epoch}".encode()).hexdigest()[:12]
        due = (
            []
            if session.started is None
            else [batch for batch in self.batches if session.started + batch["after_seconds"] <= now]
        )
        revision = f"{version}.{run}.{len(due)}"
        if not due:
            return revision, "idle", None, None
        prefix = f"L{run}-"
        events = []
        for batch in due:
            for eid, src, dst, amount, offset in batch.get("transactions", []):
                events.append(
                    Event(
                        prefix + eid,
                        "transaction",
                        prefix + src,
                        prefix + dst,
                        anchor + timedelta(minutes=offset),
                        amount,
                    )
                )
            for eid, src, dst, offset in batch.get("device_events", []):
                events.append(
                    Event(
                        prefix + eid,
                        "device_event",
                        prefix + src,
                        prefix + dst,
                        anchor + timedelta(minutes=offset),
                    )
                )
        live = Case(
            prefix + "ALERT",
            "Phân tán tiền sau cuộc gọi giả danh",
            prefix + "V",
            "Phiên mô phỏng ghi nhận dòng tiền mới sau một cuộc gọi giả danh.",
            anchor,
            tuple(events),
            "simulator",
        )
        phase = "complete" if len(due) == len(self.batches) else "running"
        return revision, phase, run, live
