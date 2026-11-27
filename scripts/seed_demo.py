"""Build the small integration dataset. All times in JSON are minute offsets from as_of."""

import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def timestamp(anchor: str, minutes: int) -> str:
    return (
        (datetime.fromisoformat(anchor) + timedelta(minutes=minutes))
        .isoformat()
        .replace("+00:00", "Z")
    )


def build(out: Path) -> dict:
    spec = json.loads((DATA / "scenario_specs.json").read_text(encoding="utf-8"))
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=out.parent, delete=False) as temp:
        path = Path(temp.name)
    try:
        db = sqlite3.connect(path)
        try:
            db.executescript((DATA / "schema.sql").read_text(encoding="utf-8"))
            for case in spec["cases"]:
                root, cid = case["root"], case["id"]
                db.execute("INSERT OR IGNORE INTO accounts VALUES (?)", (root,))
                db.execute(
                    "INSERT INTO alerts VALUES (?,?,?,?,?)",
                    (cid, case["title"], root, case["context"], spec["as_of"]),
                )
                for eid, src, dst, amount, offset in case["transactions"]:
                    db.executemany(
                        "INSERT OR IGNORE INTO accounts VALUES (?)", [(src,), (dst,)]
                    )
                    db.execute(
                        "INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?)",
                        (
                            eid,
                            cid,
                            src,
                            dst,
                            amount,
                            timestamp(spec["as_of"], offset),
                            "COMPLETED",
                            "TRANSFER",
                        ),
                    )
                for table, entity in (
                    ("device_events", "devices"),
                    ("ip_events", "ips"),
                ):
                    for eid, account, target, offset in case.get(table, []):
                        db.execute(
                            "INSERT OR IGNORE INTO accounts VALUES (?)", (account,)
                        )
                        db.execute(
                            f"INSERT OR IGNORE INTO {entity} VALUES (?)", (target,)
                        )
                        db.execute(
                            f"INSERT INTO {table} VALUES (?,?,?,?,?)",
                            (
                                eid,
                                cid,
                                account,
                                target,
                                timestamp(spec["as_of"], offset),
                            ),
                        )
            rows = {}
            for table in (
                "alerts",
                "transactions",
                "device_events",
                "ip_events",
                "accounts",
                "devices",
                "ips",
            ):
                rows[table] = db.execute(
                    f"SELECT * FROM {table} ORDER BY id"
                ).fetchall()
            digest = hashlib.sha256(
                json.dumps(rows, ensure_ascii=False, sort_keys=True).encode()
            ).hexdigest()
            manifest = {
                "version": spec["version"],
                "as_of": spec["as_of"],
                "sha256": digest,
                "counts": {name: len(records) for name, records in rows.items()},
            }
            db.execute("CREATE TABLE metadata (manifest TEXT NOT NULL)")
            db.execute("INSERT INTO metadata VALUES (?)", (json.dumps(manifest),))
            if db.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("Invalid fixture references")
            db.commit()
        finally:
            db.close()
        os.replace(path, out)
        return manifest
    finally:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DATA / "demo.sqlite")
    print(json.dumps(build(parser.parse_args().out), indent=2))
