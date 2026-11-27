PRAGMA foreign_keys = ON;
CREATE TABLE accounts (
    id TEXT PRIMARY KEY,
    account_kind TEXT NOT NULL DEFAULT 'personal' CHECK(account_kind IN ('personal','merchant','settlement','payroll')),
    display_label TEXT NOT NULL DEFAULT ''
);
CREATE TABLE merchants (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    settlement_account_id TEXT NOT NULL REFERENCES accounts(id),
    category TEXT NOT NULL
);
CREATE TABLE devices (id TEXT PRIMARY KEY);
CREATE TABLE ips (id TEXT PRIMARY KEY);
CREATE TABLE alerts (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    root_account_id TEXT NOT NULL REFERENCES accounts(id),
    reported_context TEXT NOT NULL,
    as_of TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'alert' CHECK(kind IN ('alert','control'))
);
CREATE TABLE alert_accounts (
    alert_id TEXT NOT NULL REFERENCES alerts(id),
    account_id TEXT NOT NULL REFERENCES accounts(id),
    PRIMARY KEY (alert_id, account_id)
);
CREATE TABLE transactions (
    id TEXT PRIMARY KEY,
    alert_id TEXT REFERENCES alerts(id),
    from_account_id TEXT NOT NULL REFERENCES accounts(id),
    to_account_id TEXT NOT NULL REFERENCES accounts(id),
    amount_vnd INTEGER NOT NULL CHECK(amount_vnd > 0),
    ts_utc TEXT NOT NULL,
    status TEXT NOT NULL,
    channel TEXT NOT NULL
);
CREATE TABLE device_events (
    id TEXT PRIMARY KEY,
    alert_id TEXT REFERENCES alerts(id),
    account_id TEXT NOT NULL REFERENCES accounts(id),
    device_id TEXT NOT NULL REFERENCES devices(id),
    seen_at TEXT NOT NULL
);
CREATE TABLE ip_events (
    id TEXT PRIMARY KEY,
    alert_id TEXT REFERENCES alerts(id),
    account_id TEXT NOT NULL REFERENCES accounts(id),
    ip_id TEXT NOT NULL REFERENCES ips(id),
    seen_at TEXT NOT NULL
);
CREATE INDEX tx_from_time ON transactions(from_account_id, ts_utc);
CREATE INDEX tx_to_time ON transactions(to_account_id, ts_utc);
CREATE INDEX device_time ON device_events(device_id, seen_at);
CREATE INDEX account_device_time ON device_events(account_id, seen_at);
CREATE INDEX ip_time ON ip_events(ip_id, seen_at);
CREATE INDEX tx_alert ON transactions(alert_id);
CREATE INDEX device_alert ON device_events(alert_id);
CREATE INDEX ip_alert ON ip_events(alert_id);
