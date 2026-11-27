PRAGMA foreign_keys = ON;
CREATE TABLE accounts (id TEXT PRIMARY KEY);
CREATE TABLE devices (id TEXT PRIMARY KEY);
CREATE TABLE ips (id TEXT PRIMARY KEY);
CREATE TABLE alerts (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, root_account_id TEXT NOT NULL REFERENCES accounts(id),
    reported_context TEXT NOT NULL, as_of TEXT NOT NULL
);
CREATE TABLE transactions (
    id TEXT PRIMARY KEY, alert_id TEXT NOT NULL REFERENCES alerts(id),
    from_account_id TEXT NOT NULL REFERENCES accounts(id), to_account_id TEXT NOT NULL REFERENCES accounts(id),
    amount_vnd INTEGER NOT NULL CHECK(amount_vnd > 0), ts_utc TEXT NOT NULL,
    status TEXT NOT NULL, channel TEXT NOT NULL
);
CREATE TABLE device_events (
    id TEXT PRIMARY KEY, alert_id TEXT NOT NULL REFERENCES alerts(id),
    account_id TEXT NOT NULL REFERENCES accounts(id), device_id TEXT NOT NULL REFERENCES devices(id),
    seen_at TEXT NOT NULL
);
CREATE TABLE ip_events (
    id TEXT PRIMARY KEY, alert_id TEXT NOT NULL REFERENCES alerts(id),
    account_id TEXT NOT NULL REFERENCES accounts(id), ip_id TEXT NOT NULL REFERENCES ips(id),
    seen_at TEXT NOT NULL
);
CREATE INDEX tx_from_time ON transactions(from_account_id, ts_utc);
CREATE INDEX tx_to_time ON transactions(to_account_id, ts_utc);
CREATE INDEX device_time ON device_events(device_id, seen_at);
CREATE INDEX account_device_time ON device_events(account_id, seen_at);
CREATE INDEX ip_time ON ip_events(ip_id, seen_at);
