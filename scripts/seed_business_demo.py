"""Build the opt-in LedgerSAGE demo ledger with occurrence and ingestion timestamps."""

import argparse
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.seed_demo import DATA, build, timestamp

VERSION = "business-demo-v1"

# Each transaction lists evidence id, source, destination, event offset in minutes,
# VND, channel, and optional ingestion offset in minutes relative to the event.
SCENARIOS = (
    ("B01", "alert", "Chuyển hướng tiền sau kỳ trả lương", "L-PAYER", "payroll", (
        ("LP01", "L-PAYER", "L-EMP1", -40320, 8200000, "PAYROLL"),
        ("LP02", "L-PAYER", "L-EMP2", -40319, 7700000, "PAYROLL"),
        ("LP03", "L-PAYER", "L-EMP1", -20160, 8250000, "PAYROLL"),
        ("LP04", "L-PAYER", "L-EMP2", -20159, 7700000, "PAYROLL"),
        ("LP05", "L-EMP1", "L-REGULAR", -20110, 3000000, "TRANSFER"),
        ("LP06", "L-PAYER", "L-EMP1", -90, 8400000, "PAYROLL"),
        ("LP07", "L-PAYER", "L-EMP2", -89, 7700000, "PAYROLL"),
        ("LP08", "L-PAYER", "L-NEW", -88, 7900000, "PAYROLL"),
        ("LP09", "L-EMP1", "L-SINK", -71, 7600000, "TRANSFER"),
        ("LP10", "L-EMP2", "L-SINK", -65, 7300000, "TRANSFER"),
        ("LP11", "L-NEW", "L-SINK", -59, 7100000, "TRANSFER"),
        ("LP-LATE", "L-PAYER", "L-EMP1", -3, 2400000, "PAYROLL", 12),
    )),
    ("B02", "alert", "Hoàn tiền nhiều lần và chuyển tiếp", "R-SHOP", "merchant", (
        ("RF01", "R-BUY1", "R-SHOP", -4360, 2400000, "POS"),
        ("RF02", "R-BUY2", "R-SHOP", -2930, 1900000, "QR"),
        ("RF03", "R-BUY1", "R-SHOP", -1610, 700000, "QR"),
        ("RF04", "R-SHOP", "R-BUY1", -125, 1900000, "REFUND"),
        ("RF05", "R-SHOP", "R-BUY1", -89, 1800000, "REFUND"),
        ("RF06", "R-SHOP", "R-BUY2", -86, 1600000, "REFUND"),
        ("RF07", "R-SHOP", "R-NEW", -83, 1400000, "REFUND"),
        ("RF08", "R-BUY1", "R-SINK", -67, 1750000, "TRANSFER"),
        ("RF09", "R-BUY2", "R-SINK", -63, 1420000, "TRANSFER"),
        ("RF10", "R-NEW", "R-SINK", -54, 1250000, "TRANSFER"),
        ("RF-LATE", "R-NEW", "R-SHOP", -94, 1500000, "POS", 113),
        ("RF-FUTURE", "R-SHOP", "R-BUY2", 4, 300000, "REFUND"),
    )),
    ("BC01", "control", "Trả lương đúng kỳ", "LC-PAYER", "payroll", (
        ("LCP01", "LC-PAYER", "LC-EMP1", -40320, 6900000, "PAYROLL"),
        ("LCP02", "LC-PAYER", "LC-EMP2", -40319, 7400000, "PAYROLL"),
        ("LCP03", "LC-PAYER", "LC-EMP1", -20160, 6950000, "PAYROLL"),
        ("LCP04", "LC-PAYER", "LC-EMP2", -20159, 7450000, "PAYROLL"),
        ("LCP05", "LC-EMP1", "LC-RECUR", -20090, 3600000, "TRANSFER"),
        ("LCP06", "LC-PAYER", "LC-EMP1", -91, 7000000, "PAYROLL"),
        ("LCP07", "LC-PAYER", "LC-EMP2", -90, 7500000, "PAYROLL"),
        ("LCP08", "LC-EMP1", "LC-RECUR", -31, 3650000, "TRANSFER"),
    )),
    ("BC02", "control", "Hoàn tiền từng phần cho đúng khách hàng", "RC-SHOP", "merchant", (
        ("RCF01", "RC-BUY1", "RC-SHOP", -4410, 2250000, "POS"),
        ("RCF02", "RC-BUY2", "RC-SHOP", -3000, 1500000, "QR"),
        ("RCF03", "RC-SHOP", "RC-BUY1", -125, 900000, "REFUND"),
        ("RCF04", "RC-SHOP", "RC-BUY1", -94, 1300000, "REFUND"),
        ("RCF05", "RC-SHOP", "RC-BUY2", -82, 1200000, "REFUND"),
    )),
)


def add_cases(db: sqlite3.Connection, anchor: str) -> None:
    for cid, kind, title, root, root_kind, rows in SCENARIOS:
        accounts = sorted({node for _, source, target, *_ in rows for node in (source, target)})
        db.executemany(
            "INSERT INTO accounts(id,account_kind) VALUES (?,?)",
            [(node, root_kind if node == root else "personal") for node in accounts],
        )
        db.execute(
            "INSERT INTO alerts VALUES (?, ?, ?, ?, ?, ?)",
            (cid, title, root, "Dữ liệu mô phỏng nghiệp vụ LedgerSAGE.", anchor, kind),
        )
        db.executemany("INSERT INTO alert_accounts VALUES (?,?)", [(cid, node) for node in accounts])
        for eid, source, target, offset, amount, channel, *delay in rows:
            db.execute(
                "INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?)",
                (eid, cid, source, target, amount, timestamp(anchor, offset), "COMPLETED", channel,
                 timestamp(anchor, offset + (delay[0] if delay else 2))),
            )
    db.execute("INSERT INTO devices VALUES ('L-DEVICE')")
    db.executemany("INSERT INTO device_events VALUES (?,?,?,?,?,?)", [
        ("LB-D1", "B01", "L-EMP1", "L-DEVICE", timestamp(anchor, -85), timestamp(anchor, -84)),
        ("LB-D2", "B01", "L-EMP2", "L-DEVICE", timestamp(anchor, -84), timestamp(anchor, -83)),
        ("LB-DLATE", "B01", "L-NEW", "L-DEVICE", timestamp(anchor, -16), timestamp(anchor, 15)),
    ])
    db.execute("INSERT INTO ips VALUES ('R-IP')")
    db.execute("INSERT INTO ip_events VALUES (?,?,?,?,?,?)",
               ("RB-IPLATE", "B02", "R-NEW", "R-IP", timestamp(anchor, -4), timestamp(anchor, 15)))


def build_business_demo(out: Path) -> dict:
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as scratch:
        ledger = Path(scratch) / "ledger.sqlite"
        manifest = build(ledger)
        with closing(sqlite3.connect(ledger)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            for table, occurs in (("transactions", "ts_utc"), ("device_events", "seen_at"), ("ip_events", "seen_at")):
                db.execute(f"ALTER TABLE {table} ADD COLUMN recorded_at TEXT")
                # Older demo rows have synthetic zero-ingestion lag in this new snapshot.
                db.execute(f"UPDATE {table} SET recorded_at = {occurs}")
            add_cases(db, manifest["as_of"])
            material = {}
            for table in manifest["counts"]:
                order = "alert_id, account_id" if table == "alert_accounts" else "id"
                material[table] = db.execute(f"SELECT * FROM {table} ORDER BY {order}").fetchall()
            manifest.update(
                version=VERSION,
                records_ingestion=True,
                sha256=hashlib.sha256(json.dumps(material, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
                counts={table: len(rows) for table, rows in material.items()},
            )
            db.execute("UPDATE metadata SET manifest=?", (json.dumps(manifest),))
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Invalid business demo references")
        os.replace(ledger, out)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DATA / "demo-business.sqlite")
    print(json.dumps(build_business_demo(parser.parse_args().out), ensure_ascii=False, indent=2))
