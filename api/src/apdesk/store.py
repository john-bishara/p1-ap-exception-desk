"""SQLite persistence: invoices, exceptions, drafts, approval tokens, audit log."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices (
  invoice_id TEXT PRIMARY KEY, batch TEXT NOT NULL, label TEXT NOT NULL, supplier_id TEXT NOT NULL,
  invoice_json TEXT NOT NULL, failures_json TEXT NOT NULL, diffs_json TEXT NOT NULL,
  released INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS exceptions (
  id TEXT PRIMARY KEY, invoice_id TEXT NOT NULL, explanation_de TEXT NOT NULL,
  redaction_preview TEXT NOT NULL, ai_source TEXT NOT NULL, retired INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS drafts (
  id TEXT PRIMARY KEY, exception_id TEXT NOT NULL, status TEXT NOT NULL, recipient TEXT,
  subject TEXT NOT NULL, body TEXT NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
  token_hash TEXT PRIMARY KEY, action TEXT NOT NULL, target_id TEXT NOT NULL,
  expires_at REAL NOT NULL, used INTEGER NOT NULL DEFAULT 0, fingerprint TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS file_errors (
  batch TEXT NOT NULL, file TEXT NOT NULL, error TEXT NOT NULL, ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, event TEXT NOT NULL, action TEXT,
  target_id TEXT, detail TEXT
);
"""


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._tx_depth = 0
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(tokens)").fetchall()}
        if "fingerprint" not in cols:  # databases created before tokens were bound to content
            self.db.execute("ALTER TABLE tokens ADD COLUMN fingerprint TEXT NOT NULL DEFAULT ''")
            self.db.commit()
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(exceptions)").fetchall()}
        if "retired" not in cols:  # databases created before exceptions could be retired on re-ingest
            self.db.execute("ALTER TABLE exceptions ADD COLUMN retired INTEGER NOT NULL DEFAULT 0")
            self.db.commit()
        self._add_columns("invoices", {"invoice_number": "TEXT", "po_reference": "TEXT", "gross": "TEXT"})

    def _add_columns(self, table: str, columns: dict[str, str]) -> None:
        """Forward-only migration for databases created by an earlier build (e.g. a kept Docker volume)."""
        cols = {r["name"] for r in self.db.execute(f"PRAGMA table_info({table})").fetchall()}
        for name, decl in columns.items():
            if name not in cols:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
        self.db.commit()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.db.execute(sql, params)
            if self._tx_depth == 0:
                self.db.commit()
            return cur

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """All writes inside commit together or not at all (other threads wait for the lock)."""
        with self._lock:
            self._tx_depth += 1
            try:
                yield
            except BaseException:
                self._tx_depth -= 1
                if self._tx_depth == 0:
                    self.db.rollback()
                raise
            self._tx_depth -= 1
            if self._tx_depth == 0:
                self.db.commit()

    def all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.db.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        rows = self.all(sql, params)
        return rows[0] if rows else None

    def audit(
        self, event: str, action: str | None = None, target_id: str | None = None, detail: str = ""
    ) -> None:
        self.execute(
            "INSERT INTO audit (ts, event, action, target_id, detail) VALUES (?,?,?,?,?)",
            (time.time(), event, action, target_id, detail),
        )

    @staticmethod
    def dumps(obj: Any) -> str:
        return json.dumps(obj, ensure_ascii=False, default=str, sort_keys=True)
