"""Read-only access to the rebuilt analytical database (D-027).

45 tables, 2,555 rows, every one carrying a `_lineage` entry with the SHA-256
of the CSV it came from. This is the reach the agents need: without it they
reason over prose about the data instead of the data.

Read-only is enforced three ways, because one way is a preference and three
are a control:

1. The connection opens with SQLite's `mode=ro` URI flag, so the driver itself
   rejects writes.
2. The statement is parsed before execution and anything that is not a single
   SELECT or WITH is refused.
3. Results are capped, so a careless query cannot pull the warehouse into a
   prompt.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any, Dict, List, Optional

from . import config

FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum|reindex)\b",
    re.IGNORECASE,
)
MAX_ROWS = 500


class WarehouseError(Exception):
    code = 400

    def __init__(self, message: str):
        self.error = message
        super().__init__(message)


class Warehouse:
    def __init__(self, path: Optional[str] = None):
        self.path = str(path or config.DATA_DB)

    def _connect(self) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        except sqlite3.OperationalError as exc:
            raise WarehouseError(
                f"Analytical database not readable at {self.path}: {exc}. "
                "Rebuild it from the CSV export layer (D-027)."
            ) from exc
        conn.row_factory = sqlite3.Row
        return conn

    def available(self) -> bool:
        try:
            with self._connect() as c:
                c.execute("SELECT 1").fetchone()
            return True
        except Exception:
            return False

    def tables(self) -> List[Dict[str, Any]]:
        with self._connect() as c:
            names = [
                r[0]
                for r in c.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                )
            ]
            out = []
            for n in names:
                try:
                    rows = c.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0]
                except sqlite3.Error:
                    rows = None
                cols = [r["name"] for r in c.execute(f'PRAGMA table_info("{n}")')]
                out.append({"table": n, "rows": rows, "columns": cols})
            return out

    def lineage(self, table: Optional[str] = None) -> List[Dict[str, Any]]:
        """Provenance for a table: the CSV it came from and that file's hash."""
        with self._connect() as c:
            try:
                if table:
                    cur = c.execute("SELECT * FROM _lineage WHERE table_name = ?", (table,))
                else:
                    cur = c.execute("SELECT * FROM _lineage ORDER BY table_name")
                return [dict(r) for r in cur.fetchall()]
            except sqlite3.Error:
                return []

    def headers(self, table: str) -> Dict[str, Any]:
        """Resolve `c1..cN` to the real column names.

        The 2026-07-28 rebuild loaded each sheet dump verbatim, so the tables
        carry the sheet title as column one and `c1..cN` for the rest, with the
        actual header sitting in data row 1. The data is intact and the naming
        is not, which makes every query fragile until this mapping is applied.
        Reported rather than papered over: the durable fix is a header
        promotion in the loader, tracked as a ticket.
        """
        with self._connect() as c:
            cols = [r["name"] for r in c.execute(f'PRAGMA table_info("{table}")')]
            if not cols:
                raise WarehouseError(f"No such table: {table}")
            row = c.execute(f'SELECT * FROM "{table}" LIMIT 1').fetchone()
        if not row:
            return {"table": table, "columns": cols, "resolved": {}, "header_in_row_1": False}

        first = dict(row)
        looks_like_header = sum(
            1 for v in first.values() if isinstance(v, str) and v and not v.replace(".", "").isdigit()
        ) >= max(2, len(cols) // 3)

        resolved = {}
        if looks_like_header:
            for col in cols:
                label = str(first.get(col) or "").strip().replace("\n", " ")
                if label:
                    resolved[col] = label
        return {
            "table": table,
            "columns": cols,
            "resolved": resolved,
            "header_in_row_1": looks_like_header,
            "caveat": (
                "Row 1 holds the header. Filter it out with an offset or a WHERE clause "
                "before aggregating, or the header string enters the computation."
                if looks_like_header
                else None
            ),
        }

    def query(self, sql: str, limit: int = 100) -> Dict[str, Any]:
        statement = (sql or "").strip().rstrip(";")
        if not statement:
            raise WarehouseError("Empty statement.")
        if ";" in statement:
            raise WarehouseError("One statement per call. Semicolons are refused.")
        if not re.match(r"^\s*(select|with)\b", statement, re.IGNORECASE):
            raise WarehouseError("Only SELECT and WITH are permitted. This database is read-only.")
        if FORBIDDEN.search(statement):
            raise WarehouseError(
                "Statement contains a write or schema keyword. The analytical database is "
                "read-only to every agent; the write path is the operational store."
            )

        capped = min(int(limit), MAX_ROWS)
        with self._connect() as c:
            try:
                cur = c.execute(f"SELECT * FROM ({statement}) LIMIT {capped}")
            except sqlite3.Error as exc:
                raise WarehouseError(f"SQL error: {exc}") from exc
            rows = [dict(r) for r in cur.fetchall()]

        return {
            "sql": statement,
            "row_count": len(rows),
            "truncated": len(rows) >= capped,
            "rows": rows,
            "source": self.path,
            "note": "Read-only. Every table carries a _lineage row with the source hash.",
        }
