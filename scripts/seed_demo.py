"""Build the integration dataset with scenario cases, control cases, and a 14-day background ledger."""

import argparse
import hashlib
import json
import os
import random
import sqlite3
import tempfile
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DEFAULT_SEED = 20261127
VN_TZ = timezone(timedelta(hours=7))

# Hourly activity weights in GMT+7 (00:00 .. 23:00 Vietnam local time)
HOUR_WEIGHTS = (
    1,
    1,
    1,
    1,
    1,
    2,
    4,
    7,
    11,
    14,
    15,
    14,
    12,
    11,
    13,
    14,
    14,
    13,
    12,
    11,
    9,
    6,
    4,
    2,
)
MERCHANT_CATEGORIES = (
    "grocery",
    "coffee",
    "pharmacy",
    "ecommerce",
    "dining",
    "utilities",
    "telecom",
    "electronics",
)

# Background entity counts sized so total dataset reaches ~320 accounts, ~180 devices, ~80 IPs, ~45 merchants, ~3,200 txs.
BG_PERSONAL_COUNT = 180
BG_MERCHANT_COUNT = 44
BG_PAYROLL_COUNT = 10
BG_DEVICE_COUNT = 173
BG_IP_COUNT = 78
BG_TX_COUNT = 3166
BG_DEVICE_EVENT_COUNT = 900
BG_IP_EVENT_COUNT = 600


def timestamp(anchor: str, minutes: int) -> str:
    return (
        (datetime.fromisoformat(anchor) + timedelta(minutes=minutes))
        .isoformat()
        .replace("+00:00", "Z")
    )


def _format_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _sample_bg_time(rng: random.Random, anchor_dt: datetime) -> str:
    window_start = anchor_dt - timedelta(days=14)
    window_end = anchor_dt - timedelta(minutes=1)
    anchor_local = anchor_dt.astimezone(VN_TZ)
    day_back = rng.randrange(0, 14)
    local_hour = rng.choices(range(24), weights=HOUR_WEIGHTS, k=1)[0]
    local_minute = rng.randrange(0, 60)
    local_second = rng.randrange(0, 60)
    local_date = (anchor_local - timedelta(days=day_back)).date()
    candidate = datetime(
        local_date.year,
        local_date.month,
        local_date.day,
        local_hour,
        local_minute,
        local_second,
        tzinfo=VN_TZ,
    ).astimezone(UTC)
    if candidate > window_end:
        candidate -= timedelta(days=1)
    if candidate < window_start:
        candidate += timedelta(days=1)
    candidate = max(window_start, min(window_end, candidate))
    return _format_utc(candidate)


def _upsert_account(
    db: sqlite3.Connection,
    account_id: str,
    account_kind: str = "personal",
    display_label: str = "",
) -> None:
    db.execute(
        "INSERT OR IGNORE INTO accounts (id, account_kind, display_label) VALUES (?,?,?)",
        (account_id, account_kind, display_label or account_id),
    )
    if account_kind != "personal":
        db.execute(
            "UPDATE accounts SET account_kind = ? WHERE id = ?",
            (account_kind, account_id),
        )


def _populate_background(db: sqlite3.Connection, anchor: str, seed: int) -> None:
    rng = random.Random(seed)
    anchor_dt = datetime.fromisoformat(anchor)

    personal_ids = [f"BGA-U{i:03d}" for i in range(1, BG_PERSONAL_COUNT + 1)]
    merchant_acc_ids = [f"BGA-M{i:03d}" for i in range(1, BG_MERCHANT_COUNT + 1)]
    settlement_acc_ids = [f"BGA-S{i:03d}" for i in range(1, BG_MERCHANT_COUNT + 1)]
    payroll_acc_ids = [f"BGA-P{i:03d}" for i in range(1, BG_PAYROLL_COUNT + 1)]
    device_ids = [f"BGD{i:03d}" for i in range(1, BG_DEVICE_COUNT + 1)]
    ip_ids = [f"BGIP{i:03d}" for i in range(1, BG_IP_COUNT + 1)]

    account_rows = [
        *((acc, "personal", acc) for acc in personal_ids),
        *((acc, "merchant", acc) for acc in merchant_acc_ids),
        *((acc, "settlement", acc) for acc in settlement_acc_ids),
        *((acc, "payroll", acc) for acc in payroll_acc_ids),
    ]
    db.executemany(
        "INSERT INTO accounts (id, account_kind, display_label) VALUES (?,?,?)",
        account_rows,
    )
    merchant_rows = [
        (
            f"BGM{i:03d}",
            merchant_acc_ids[i - 1],
            settlement_acc_ids[i - 1],
            MERCHANT_CATEGORIES[(i - 1) % len(MERCHANT_CATEGORIES)],
        )
        for i in range(1, BG_MERCHANT_COUNT + 1)
    ]
    db.executemany(
        "INSERT INTO merchants (id, account_id, settlement_account_id, category) VALUES (?,?,?,?)",
        merchant_rows,
    )
    db.executemany("INSERT INTO devices (id) VALUES (?)", [(d,) for d in device_ids])
    db.executemany("INSERT INTO ips (id) VALUES (?)", [(ip,) for ip in ip_ids])

    merchant_pairs = list(zip(merchant_acc_ids, settlement_acc_ids, strict=True))
    tx_rows = []
    for idx in range(1, BG_TX_COUNT + 1):
        roll = rng.random()
        status = "FAILED" if rng.random() < 0.04 else "COMPLETED"
        if roll < 0.45:
            src = rng.choice(personal_ids)
            dst = rng.choice(merchant_acc_ids)
            amount = rng.randrange(25, 2501) * 1000
            channel = rng.choice(("POS", "QR", "TRANSFER"))
        elif roll < 0.80:
            src, dst = rng.sample(personal_ids, 2)
            amount = rng.randrange(50, 15001) * 1000
            channel = "TRANSFER"
        elif roll < 0.90:
            src, dst = rng.choice(merchant_pairs)
            amount = rng.randrange(1000, 45001) * 1000
            channel = "SETTLEMENT"
        elif roll < 0.95:
            src = rng.choice(payroll_acc_ids)
            dst = rng.choice(personal_ids)
            amount = rng.randrange(7000, 35001) * 1000
            channel = "PAYROLL"
        else:
            src = rng.choice(merchant_acc_ids)
            dst = rng.choice(personal_ids)
            amount = rng.randrange(50, 2001) * 1000
            channel = "REFUND"
        tx_rows.append(
            (
                f"BGT{idx:05d}",
                None,
                src,
                dst,
                amount,
                _sample_bg_time(rng, anchor_dt),
                status,
                channel,
            )
        )
    db.executemany(
        "INSERT INTO transactions (id, alert_id, from_account_id, to_account_id, amount_vnd, ts_utc, status, channel) "
        "VALUES (?,?,?,?,?,?,?,?)",
        tx_rows,
    )

    device_event_rows = []
    # Assign primary devices to personal accounts to look realistic
    primary_devices = {acc: device_ids[i % len(device_ids)] for i, acc in enumerate(personal_ids)}
    for idx in range(1, BG_DEVICE_EVENT_COUNT + 1):
        acc = rng.choice(personal_ids)
        dev = primary_devices[acc] if rng.random() < 0.85 else rng.choice(device_ids)
        device_event_rows.append(
            (f"BGE{idx:05d}", None, acc, dev, _sample_bg_time(rng, anchor_dt))
        )
    db.executemany(
        "INSERT INTO device_events (id, alert_id, account_id, device_id, seen_at) VALUES (?,?,?,?,?)",
        device_event_rows,
    )

    ip_event_rows = []
    for idx in range(1, BG_IP_EVENT_COUNT + 1):
        acc = rng.choice(personal_ids)
        ip = rng.choice(ip_ids)
        ip_event_rows.append(
            (f"BGI{idx:05d}", None, acc, ip, _sample_bg_time(rng, anchor_dt))
        )
    db.executemany(
        "INSERT INTO ip_events (id, alert_id, account_id, ip_id, seen_at) VALUES (?,?,?,?,?)",
        ip_event_rows,
    )


def build(out: Path, seed: int = DEFAULT_SEED) -> dict:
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
                kind = case.get("kind", "alert")
                account_kinds = case.get("account_kinds", {})
                scoped: set[str] = {root}
                _upsert_account(db, root, account_kinds.get(root, "personal"))
                for acc_id, acc_kind in account_kinds.items():
                    _upsert_account(db, acc_id, acc_kind)
                    scoped.add(acc_id)
                db.execute(
                    "INSERT INTO alerts (id, title, root_account_id, reported_context, as_of, kind) "
                    "VALUES (?,?,?,?,?,?)",
                    (cid, case["title"], root, case["context"], spec["as_of"], kind),
                )
                for merchant in case.get("merchants", []):
                    _upsert_account(
                        db,
                        merchant["account_id"],
                        account_kinds.get(merchant["account_id"], "merchant"),
                    )
                    _upsert_account(
                        db,
                        merchant["settlement_account_id"],
                        account_kinds.get(merchant["settlement_account_id"], "settlement"),
                    )
                    scoped.update((merchant["account_id"], merchant["settlement_account_id"]))
                    db.execute(
                        "INSERT INTO merchants (id, account_id, settlement_account_id, category) "
                        "VALUES (?,?,?,?)",
                        (
                            merchant["id"],
                            merchant["account_id"],
                            merchant["settlement_account_id"],
                            merchant["category"],
                        ),
                    )
                for raw_tx in case["transactions"]:
                    eid, src, dst, amount, offset = raw_tx[:5]
                    status = raw_tx[5] if len(raw_tx) > 5 else "COMPLETED"
                    channel = raw_tx[6] if len(raw_tx) > 6 else "TRANSFER"
                    _upsert_account(db, src, account_kinds.get(src, "personal"))
                    _upsert_account(db, dst, account_kinds.get(dst, "personal"))
                    scoped.update((src, dst))
                    db.execute(
                        "INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?)",
                        (
                            eid,
                            cid,
                            src,
                            dst,
                            amount,
                            timestamp(spec["as_of"], offset),
                            status,
                            channel,
                        ),
                    )
                for table, entity in (
                    ("device_events", "devices"),
                    ("ip_events", "ips"),
                ):
                    for eid, account, target, offset in case.get(table, []):
                        _upsert_account(db, account, account_kinds.get(account, "personal"))
                        scoped.add(account)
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
                db.executemany(
                    "INSERT OR IGNORE INTO alert_accounts (alert_id, account_id) VALUES (?,?)",
                    [(cid, acc_id) for acc_id in sorted(scoped)],
                )

            _populate_background(db, spec["as_of"], seed)

            rows = {}
            table_orders = (
                ("alerts", "id"),
                ("alert_accounts", "alert_id, account_id"),
                ("merchants", "id"),
                ("transactions", "id"),
                ("device_events", "id"),
                ("ip_events", "id"),
                ("accounts", "id"),
                ("devices", "id"),
                ("ips", "id"),
            )
            for table, order_by in table_orders:
                rows[table] = db.execute(
                    f"SELECT * FROM {table} ORDER BY {order_by}"
                ).fetchall()
            digest = hashlib.sha256(
                json.dumps(rows, ensure_ascii=False, sort_keys=True).encode()
            ).hexdigest()
            manifest = {
                "version": spec["version"],
                "as_of": spec["as_of"],
                "seed": seed,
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
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()
    print(json.dumps(build(args.out, seed=args.seed), indent=2))
