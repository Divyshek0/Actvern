"""Small transactional local store. SQLite is the demo adapter, not production storage."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
  grants TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS customers (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS requests (
  id TEXT PRIMARY KEY, agent_id TEXT NOT NULL REFERENCES agents(id),
  request_key TEXT NOT NULL, action TEXT NOT NULL, customer_id TEXT NOT NULL,
  next_status TEXT, status TEXT NOT NULL, decision TEXT NOT NULL, policy_version TEXT NOT NULL,
  result TEXT, created_at TEXT NOT NULL, UNIQUE(agent_id, request_key)
);
CREATE TABLE IF NOT EXISTS audit (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT NOT NULL,
  event TEXT NOT NULL, actor TEXT NOT NULL, details TEXT NOT NULL, created_at TEXT NOT NULL
);
"""
class Store:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as con:
            con.executescript(SCHEMA)
            con.execute("INSERT OR IGNORE INTO customers VALUES (?, ?, ?)",
                        ("demo-001", "Example Customer", "active"))

    @contextmanager
    def transaction(self):
        con = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        try:
            con.execute("BEGIN IMMEDIATE")
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()
