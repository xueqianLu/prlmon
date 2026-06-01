import sqlite3
import os
import threading
from contextlib import contextmanager
from app.config import settings

_local = threading.local()

DDL = """
CREATE TABLE IF NOT EXISTS pool_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collected_at INTEGER NOT NULL,
    hashrate REAL,
    total_accounts INTEGER,
    total_workers INTEGER,
    network_hashrate REAL
);

CREATE TABLE IF NOT EXISTS account_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collected_at INTEGER NOT NULL,
    account TEXT NOT NULL,
    hashrate REAL,
    connected_workers INTEGER,
    gpu_count INTEGER,
    pending_total REAL
);

CREATE TABLE IF NOT EXISTS account_workers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collected_at INTEGER NOT NULL,
    account TEXT NOT NULL,
    worker_id TEXT,
    worker_name TEXT,
    ip TEXT,
    version TEXT,
    hashrate REAL,
    gpu_count INTEGER
);

CREATE TABLE IF NOT EXISTS income_epochs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    tx_timestamp INTEGER NOT NULL,
    amount REAL NOT NULL,
    epoch_start TEXT,
    epoch_end TEXT,
    reason TEXT,
    UNIQUE(account, tx_timestamp, amount, reason)
);

CREATE TABLE IF NOT EXISTS withdrawals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    tx_timestamp INTEGER NOT NULL,
    amount REAL NOT NULL,
    reason TEXT,
    UNIQUE(account, tx_timestamp, amount, reason)
);

CREATE TABLE IF NOT EXISTS pending_rewards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collected_at INTEGER NOT NULL,
    account TEXT NOT NULL,
    epoch_label TEXT,
    amount REAL,
    share REAL,
    immature_tx INTEGER
);

CREATE TABLE IF NOT EXISTS gpu_benchmarks (
    gpu TEXT PRIMARY KEY,
    hashrate_ths REAL NOT NULL,
    power_w REAL NOT NULL,
    image_url TEXT,
    updated_at INTEGER NOT NULL
);
"""


def init_db():
    db_path = settings.db_path
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    with get_conn() as conn:
        conn.executescript(DDL)
        # Lightweight migration for existing DBs.
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(pool_stats)").fetchall()}
        if "network_hashrate" not in cols:
            conn.execute("ALTER TABLE pool_stats ADD COLUMN network_hashrate REAL")


@contextmanager
def get_conn():
    conn = sqlite3.connect(settings.db_path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
