"""
app/db.py
SQLite database setup with automatic schema creation on first connect.

When DB_PATH is ":memory:", a single shared connection is reused so that
all callers see the same data within one process (important for tests).
Callers can safely call conn.close() — it becomes a no-op for the shared
in-memory connection.
"""

import sqlite3
import os
from contextlib import contextmanager

DB_PATH = os.environ.get("SI_DB_PATH", "store_intelligence.db")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS events (
    event_id   TEXT PRIMARY KEY,
    store_id   TEXT NOT NULL,
    camera_id  TEXT NOT NULL,
    visitor_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    timestamp  TEXT NOT NULL,
    zone_id    TEXT,
    dwell_ms   INTEGER DEFAULT 0,
    is_staff   INTEGER DEFAULT 0,
    confidence REAL DEFAULT 1.0,
    metadata   TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS pos_transactions (
    transaction_id  TEXT PRIMARY KEY,
    store_id        TEXT NOT NULL,
    timestamp       TEXT NOT NULL,
    basket_value_inr REAL DEFAULT 0.0
);

CREATE INDEX IF NOT EXISTS idx_store_time  ON events(store_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_visitor     ON events(visitor_id);
CREATE INDEX IF NOT EXISTS idx_event_type  ON events(event_type);
"""

# Singleton connection used only for :memory: databases
_memory_conn: sqlite3.Connection | None = None


class _SafeConn:
    """
    Thin proxy around sqlite3.Connection.
    When wrapping the shared in-memory connection, .close() is a no-op
    so callers can use the normal try/finally pattern without accidents.
    """

    def __init__(self, conn: sqlite3.Connection, closable: bool):
        self._conn = conn
        self._closable = closable

    # Forward attribute access to the real connection
    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        if self._closable:
            self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _init_db(conn: sqlite3.Connection):
    """Run schema migration idempotently."""
    conn.executescript(_SCHEMA_SQL)
    conn.commit()


def get_db():
    """
    Return a SQLite connection.  Tables are created automatically
    if they do not already exist.

    For in-memory databases the same underlying connection is returned
    every time (wrapped so that .close() is safe to call).
    """
    global _memory_conn

    if DB_PATH == ":memory:":
        if _memory_conn is None:
            _memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
            _memory_conn.row_factory = sqlite3.Row
            _memory_conn.execute("PRAGMA foreign_keys=ON")
            _init_db(_memory_conn)
        return _SafeConn(_memory_conn, closable=False)

    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    _init_db(conn)
    return _SafeConn(conn, closable=True)


def reset_db():
    """
    Drop and recreate all tables.  Used by tests to isolate state.
    """
    global _memory_conn
    if _memory_conn is not None:
        _memory_conn.close()
        _memory_conn = None


@contextmanager
def get_db_ctx():
    """Context-manager wrapper around get_db()."""
    conn = get_db()
    try:
        yield conn
    finally:
        conn.close()
