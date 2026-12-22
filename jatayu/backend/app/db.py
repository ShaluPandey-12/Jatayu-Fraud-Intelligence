import json
import shutil
import sqlite3
import time
from contextlib import contextmanager

from .config import ALERT_THRESHOLD, DB_PATH, DEFAULT_WEIGHTS

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts(
  account_id TEXT PRIMARY KEY, customer_name TEXT, home_country TEXT DEFAULT 'IN',
  home_lat REAL, home_lon REAL, flagged INTEGER DEFAULT 0, frozen INTEGER DEFAULT 0, balance REAL DEFAULT 0,
  gender TEXT DEFAULT 'M', age INTEGER DEFAULT 35, city_pop INTEGER DEFAULT 1000000,
  state TEXT, job TEXT
);
CREATE TABLE IF NOT EXISTS transactions(
  txn_id TEXT PRIMARY KEY, ts TEXT, account_id TEXT, dest_account_id TEXT, amount REAL,
  txn_type TEXT, category TEXT, merchant TEXT, country TEXT, lat REAL, lon REAL,
  device_id TEXT, device_type TEXT, ip TEXT,
  old_balance_org REAL DEFAULT 0, new_balance_org REAL DEFAULT 0,
  old_balance_dest REAL DEFAULT 0, new_balance_dest REAL DEFAULT 0,
  is_fraud_label INTEGER DEFAULT 0, batch_id TEXT,
  model_name TEXT, model_score REAL DEFAULT 0, behavior_score REAL DEFAULT 0,
  network_score REAL DEFAULT 0, anomaly_score REAL DEFAULT 0, risk_score REAL DEFAULT 0,
  rule_flag INTEGER DEFAULT 0, status TEXT DEFAULT 'none',
  reasons TEXT DEFAULT '[]', signals TEXT DEFAULT '{}', ml_detail TEXT DEFAULT '{}',
  agent_report TEXT
);
CREATE TABLE IF NOT EXISTS feedback(
  id INTEGER PRIMARY KEY AUTOINCREMENT, txn_id TEXT, account_id TEXT,
  verdict TEXT, notes TEXT, actor TEXT, ts TEXT
);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS users(
  phone TEXT PRIMARY KEY, name TEXT, role TEXT, active INTEGER DEFAULT 1, created_at TEXT
);
CREATE TABLE IF NOT EXISTS otps(
  phone TEXT PRIMARY KEY, code_hash TEXT, expires_at REAL, attempts INTEGER DEFAULT 0, last_sent REAL
);
CREATE TABLE IF NOT EXISTS sessions(
  sid TEXT PRIMARY KEY, phone TEXT, role TEXT, created_at REAL, last_seen REAL, expires_at REAL,
  revoked INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS notifications(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, level TEXT, title TEXT, body TEXT,
  account_id TEXT, txn_id TEXT, read INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, role TEXT, action TEXT, target TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS upload_batches(
  batch_id TEXT PRIMARY KEY, ts TEXT, uploader TEXT, uploader_name TEXT, filename TEXT,
  status TEXT, rows_total INTEGER DEFAULT 0, rows_ok INTEGER DEFAULT 0, rows_rejected INTEGER DEFAULT 0,
  new_alerts INTEGER DEFAULT 0, accounts_alerted INTEGER DEFAULT 0, summary TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS rules(
  rule_id TEXT PRIMARY KEY, name TEXT, description TEXT, condition_type TEXT, threshold REAL,
  severity TEXT DEFAULT 'MEDIUM', weight REAL DEFAULT 5, enabled INTEGER DEFAULT 1, updated_by TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS case_meta(
  account_id TEXT PRIMARY KEY, status TEXT DEFAULT 'Open', assignee TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS case_notes(
  id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT, ts TEXT, author TEXT, kind TEXT, text TEXT
);
CREATE INDEX IF NOT EXISTS idx_notes_account ON case_notes(account_id);
CREATE INDEX IF NOT EXISTS idx_txn_account ON transactions(account_id, ts);
CREATE INDEX IF NOT EXISTS idx_txn_status ON transactions(status);
CREATE INDEX IF NOT EXISTS idx_txn_batch ON transactions(batch_id);
"""


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


@contextmanager
def conn_ctx():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    """Create tables. If an older schema version is found the file is backed up and recreated."""
    if DB_PATH.exists() and DB_PATH.stat().st_size > 0:
        probe = sqlite3.connect(DB_PATH)
        version = probe.execute("PRAGMA user_version").fetchone()[0]
        probe.close()
        if version not in (0, SCHEMA_VERSION):
            backup = DB_PATH.with_suffix(f".bak-{int(time.time())}")
            shutil.move(str(DB_PATH), str(backup))
            print(f"[db] schema v{version} -> v{SCHEMA_VERSION}: old database moved to {backup.name}")
    with conn_ctx() as c:
        c.executescript(SCHEMA)
        c.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


def fetch_all(sql, params=()):
    with conn_ctx() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def fetch_one(sql, params=()):
    rows = fetch_all(sql, params)
    return rows[0] if rows else None


def run(sql, params=()):
    with conn_ctx() as c:
        c.execute(sql, params)


def run_many(sql, seq):
    with conn_ctx() as c:
        c.executemany(sql, seq)


def get_setting(key, default=None):
    r = fetch_one("SELECT value FROM settings WHERE key=?", (key,))
    return json.loads(r["value"]) if r else default


def set_setting(key, value):
    run("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)))


def get_weights():
    w = get_setting("weights", None)
    if not w or set(w) != set(DEFAULT_WEIGHTS):
        return dict(DEFAULT_WEIGHTS)
    return w


def get_threshold():
    return get_setting("threshold", ALERT_THRESHOLD)
