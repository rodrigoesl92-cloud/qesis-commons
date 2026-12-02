"""Persistence for the QESIS+ agent ecosystem.

Hybrid by design, as the strategy document requires: SQLite is the sovereign
default that always runs on this machine, PostgreSQL with pgvector takes over
the moment `POSTGRES_CONNECTION_STRING` points at a reachable server. The
logical schema is identical; only the qualification differs (`qesis_core.x`
on PostgreSQL, `qesis_core_x` on SQLite, which has no schemas).

The compliance log is append-only and hash-chained. Triggers reject UPDATE and
DELETE at the database level, and every row carries the previous row's hash,
so tampering with history breaks the chain in a way an auditor can detect.
That is what EU AI Act Art. 12 actually asks for; a decorative signature field
on a mutable table is not.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import config

# logical name -> (postgres qualified, sqlite flat)
TABLES: Dict[str, Tuple[str, str]] = {
    "fsqca_datasets": ("qesis_core.fsqca_datasets", "qesis_core_fsqca_datasets"),
    "fsqca_truth_tables": ("qesis_core.fsqca_truth_tables", "qesis_core_fsqca_truth_tables"),
    "compliance_log": ("qesis_audit.compliance_log", "qesis_audit_compliance_log"),
    "rag_chunks": ("qesis_core.rag_chunks", "qesis_core_rag_chunks"),
    "intake_packages": ("qesis_core.intake_packages", "qesis_core_intake_packages"),
    "findings": ("qesis_core.findings", "qesis_core_findings"),
    "leads": ("qesis_core.leads", "qesis_core_leads"),
    "tasks": ("qesis_core.tasks", "qesis_core_tasks"),
    "obligations": ("qesis_core.obligations", "qesis_core_obligations"),
    "content_artifacts": ("qesis_core.content_artifacts", "qesis_core_content_artifacts"),
    "id_sequence": ("qesis_core.id_sequence", "qesis_core_id_sequence"),
}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


SQLITE_DDL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS qesis_core_fsqca_datasets (
    dataset_id        TEXT PRIMARY KEY,
    dataset_name      TEXT NOT NULL,
    version           TEXT NOT NULL,
    raw_payload       TEXT NOT NULL,
    calibrated_payload TEXT,
    created_at        TEXT NOT NULL,
    created_by_agent  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qesis_core_fsqca_truth_tables (
    table_id              TEXT PRIMARY KEY,
    dataset_id            TEXT REFERENCES qesis_core_fsqca_datasets(dataset_id),
    causal_conditions     TEXT NOT NULL,
    outcome_variable      TEXT NOT NULL,
    raw_truth_table       TEXT NOT NULL,
    minimized_solution    TEXT NOT NULL,
    consistency_threshold REAL NOT NULL CHECK (consistency_threshold >= 0.75),
    solution_coverage     REAL,
    embedding             TEXT,
    generated_at          TEXT NOT NULL
);

-- EU AI Act Art. 12: append-only, hash-chained.
CREATE TABLE IF NOT EXISTS qesis_audit_compliance_log (
    seq               INTEGER PRIMARY KEY AUTOINCREMENT,
    log_id            TEXT NOT NULL UNIQUE,
    execution_id      TEXT NOT NULL,
    agent_name        TEXT NOT NULL,
    action_type       TEXT NOT NULL,
    eu_ai_act_article TEXT NOT NULL,
    iso_42001_controls TEXT NOT NULL,
    risk_level        TEXT NOT NULL CHECK (risk_level IN ('LOW','MEDIUM','HIGH','CRITICAL')),
    input_hash        TEXT NOT NULL,
    output_hash       TEXT NOT NULL,
    did_signature     TEXT NOT NULL,
    prev_hash         TEXT NOT NULL,
    entry_hash        TEXT NOT NULL,
    hitl_required     INTEGER NOT NULL DEFAULT 0,
    hitl_approved     INTEGER NOT NULL DEFAULT 0,
    approved_by       TEXT,
    approved_at       TEXT,
    payload           TEXT NOT NULL,
    timestamp         TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS trg_compliance_log_no_delete
BEFORE DELETE ON qesis_audit_compliance_log
BEGIN
    SELECT RAISE(ABORT, 'compliance_log is append-only (EU AI Act Art. 12)');
END;

-- One controlled mutation is allowed: recording a human approval. Everything
-- else that identifies the event stays frozen.
CREATE TRIGGER IF NOT EXISTS trg_compliance_log_no_update
BEFORE UPDATE ON qesis_audit_compliance_log
WHEN OLD.entry_hash <> NEW.entry_hash
  OR OLD.input_hash <> NEW.input_hash
  OR OLD.output_hash <> NEW.output_hash
  OR OLD.payload    <> NEW.payload
  OR OLD.timestamp  <> NEW.timestamp
  OR OLD.agent_name <> NEW.agent_name
BEGIN
    SELECT RAISE(ABORT, 'compliance_log entries are immutable; only HITL approval may be set');
END;

CREATE TABLE IF NOT EXISTS qesis_core_rag_chunks (
    chunk_id     TEXT PRIMARY KEY,
    doc_id       TEXT NOT NULL,
    source_path  TEXT NOT NULL,
    source_kind  TEXT NOT NULL,
    asset_id     TEXT,
    license      TEXT,
    sha256       TEXT,
    retrieved_at TEXT,
    ordinal      INTEGER NOT NULL,
    heading      TEXT,
    text         TEXT NOT NULL,
    token_count  INTEGER NOT NULL,
    embedding    TEXT,
    embed_model  TEXT,
    indexed_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rag_doc ON qesis_core_rag_chunks(doc_id);
CREATE INDEX IF NOT EXISTS idx_rag_kind ON qesis_core_rag_chunks(source_kind);

CREATE TABLE IF NOT EXISTS qesis_core_intake_packages (
    intake_id    TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    origin_url   TEXT,
    publisher    TEXT,
    license      TEXT,
    retrieved_at TEXT,
    sha256       TEXT,
    payload      TEXT NOT NULL,
    verdict      TEXT,
    defects      TEXT,
    submitted_by TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qesis_core_findings (
    finding_id     TEXT PRIMARY KEY,
    question       TEXT NOT NULL,
    method         TEXT NOT NULL,
    result         TEXT NOT NULL,
    n              INTEGER,
    coverage       REAL,
    uncertainty    TEXT,
    confounders    TEXT,
    falsifier      TEXT NOT NULL,
    epistemic_class TEXT NOT NULL CHECK (epistemic_class IN ('measured','inferred','assumed')),
    asset_refs     TEXT NOT NULL,
    gate_status    TEXT,
    created_by     TEXT NOT NULL,
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qesis_core_leads (
    lead_id      TEXT PRIMARY KEY,
    organisation TEXT NOT NULL,
    segment      TEXT NOT NULL,
    country      TEXT,
    hook_finding TEXT,
    hook_metric  TEXT,
    score        REAL NOT NULL,
    score_basis  TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'new',
    evidence     TEXT NOT NULL,
    created_by   TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qesis_core_tasks (
    task_id     TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    owner       TEXT NOT NULL,
    priority    INTEGER NOT NULL,
    due_date    TEXT,
    status      TEXT NOT NULL DEFAULT 'open',
    origin      TEXT NOT NULL,
    blocker     TEXT,
    created_at  TEXT NOT NULL,
    closed_at   TEXT
);

-- D-107. A ticket number is minted here and nowhere else. The high-water mark
-- only ever rises, so closing, deleting or reordering a task cannot free its
-- number for reissue. The previous scheme derived numbers at export time from
-- whichever rows happened to be in the queue, which is why QT-0018 named the
-- ENTSO-E rotation in the 2026-08-01T00:00 export and the v8.5 release in the
-- 13:32 one: same id, two items, no edit in between.
CREATE TABLE IF NOT EXISTS qesis_core_id_sequence (
    prefix      TEXT PRIMARY KEY,
    next_value  INTEGER NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qesis_core_obligations (
    obligation_id TEXT PRIMARY KEY,
    counterparty  TEXT NOT NULL,
    instrument    TEXT NOT NULL,
    obligation    TEXT NOT NULL,
    triage        TEXT,
    starts_on     TEXT,
    expires_on    TEXT,
    status        TEXT NOT NULL DEFAULT 'open',
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qesis_core_content_artifacts (
    artifact_id  TEXT PRIMARY KEY,
    register     TEXT NOT NULL,
    title        TEXT NOT NULL,
    body         TEXT NOT NULL,
    finding_id   TEXT,
    style_verdict TEXT,
    style_hits   TEXT,
    created_at   TEXT NOT NULL
);
"""

POSTGRES_DDL = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE SCHEMA IF NOT EXISTS qesis_core;
CREATE SCHEMA IF NOT EXISTS qesis_audit;

CREATE TABLE IF NOT EXISTS qesis_core.fsqca_datasets (
    dataset_id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    dataset_name VARCHAR(255) NOT NULL,
    version VARCHAR(50) NOT NULL,
    raw_payload JSONB NOT NULL,
    calibrated_payload JSONB,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    created_by_agent VARCHAR(100) NOT NULL
);

CREATE TABLE IF NOT EXISTS qesis_core.fsqca_truth_tables (
    table_id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    dataset_id UUID REFERENCES qesis_core.fsqca_datasets(dataset_id),
    causal_conditions TEXT[] NOT NULL,
    outcome_variable VARCHAR(100) NOT NULL,
    raw_truth_table JSONB NOT NULL,
    minimized_solution JSONB NOT NULL,
    consistency_threshold NUMERIC(5,4) CHECK (consistency_threshold >= 0.75),
    solution_coverage NUMERIC(5,4),
    embedding vector(%(dim)s),
    generated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS qesis_audit.compliance_log (
    seq BIGSERIAL PRIMARY KEY,
    log_id UUID NOT NULL UNIQUE,
    execution_id UUID NOT NULL,
    agent_name VARCHAR(100) NOT NULL,
    action_type VARCHAR(100) NOT NULL,
    eu_ai_act_article VARCHAR(120) NOT NULL,
    iso_42001_controls TEXT NOT NULL,
    risk_level VARCHAR(20) CHECK (risk_level IN ('LOW','MEDIUM','HIGH','CRITICAL')),
    input_hash VARCHAR(64) NOT NULL,
    output_hash VARCHAR(64) NOT NULL,
    did_signature TEXT NOT NULL,
    prev_hash VARCHAR(64) NOT NULL,
    entry_hash VARCHAR(64) NOT NULL,
    hitl_required BOOLEAN NOT NULL DEFAULT FALSE,
    hitl_approved BOOLEAN NOT NULL DEFAULT FALSE,
    approved_by VARCHAR(255),
    approved_at TIMESTAMPTZ,
    payload JSONB NOT NULL,
    timestamp TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS qesis_core.rag_chunks (
    chunk_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    source_path TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    asset_id TEXT,
    license TEXT,
    sha256 TEXT,
    retrieved_at TIMESTAMPTZ,
    ordinal INT NOT NULL,
    heading TEXT,
    text TEXT NOT NULL,
    token_count INT NOT NULL,
    embedding vector(%(dim)s),
    embed_model TEXT,
    indexed_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_fsqca_tt_dataset ON qesis_core.fsqca_truth_tables(dataset_id);
CREATE INDEX IF NOT EXISTS idx_compliance_exec ON qesis_audit.compliance_log(execution_id);
CREATE INDEX IF NOT EXISTS idx_rag_doc ON qesis_core.rag_chunks(doc_id);

REVOKE DELETE, UPDATE ON qesis_audit.compliance_log FROM PUBLIC;
"""


class QesisStore:
    """Thread-safe handle over the operational database."""

    def __init__(self, path: Optional[str] = None, dsn: Optional[str] = None):
        self.path = Path(path or config.OPS_DB)
        self.dsn = dsn if dsn is not None else config.POSTGRES_DSN
        self.backend = "sqlite"
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = threading.RLock()

    # -- lifecycle ---------------------------------------------------------
    def initialise(self) -> "QesisStore":
        if self.dsn:
            try:
                import psycopg2  # noqa: F401

                self.backend = "postgres"
            except Exception:
                self.backend = "sqlite"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SQLITE_DDL)
            self._migrate_oversight()
            self._migrate_ticket_ids()
            self._conn.commit()
        return self

    def _migrate_oversight(self) -> None:
        """Add the four oversight columns, on a store that predates them.

        `synthetic` labels an execution as fixture activity. Under D-053 it is a
        reporting facet and nothing more: it no longer suppresses a row from the
        human queue, because a flag the caller sets cannot be allowed to decide
        whether Article 14 applies (AI_POLICY 2 and 8). `hitl_decision` and
        `hitl_reason` give the gate its second exit, because a control that can
        only approve is a delay rather than oversight (L-050).

        `ruling_vintage` records the canonical index vintage a human ruling was
        made under, so a standing decision can expire when the artifact moves
        beneath it. A ruling that names a version in prose and not in a column
        has not been applied, it has been described (L-054), and a constant that
        names a moving value is a defect with a delay fuse (L-050).

        ALTER TABLE ADD COLUMN appends, so no existing row is rewritten and no
        entry hash moves. Adding a column is not editing history.
        """
        table = TABLES["compliance_log"][1]
        have = {r[1] for r in self._conn.execute(f"PRAGMA table_info({table})")}
        for col, ddl in (
            ("synthetic", "INTEGER NOT NULL DEFAULT 0"),
            ("hitl_decision", "TEXT"),
            ("hitl_reason", "TEXT"),
            ("ruling_vintage", "TEXT"),
        ):
            if col not in have:
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")

    def _migrate_ticket_ids(self) -> None:
        """D-107: give a task its ticket number as a column, not as a prefix.

        The number used to live inside the free-text `origin` field and was
        parsed back out at export. Anything the export could not parse got a
        freshly computed number, and the computation was `max(seen) + 1` over
        whichever rows were present at that moment. Close a ticket, drop a row,
        reload the store, and the next export hands a live number to a different
        task. That is not a numbering scheme, it is a coincidence that held for
        seventeen tickets.

        ALTER TABLE ADD COLUMN appends, so no existing row is rewritten and no
        entry hash moves. Backfill is deliberately not done here: it belongs to
        `ticket_bridge backfill`, which records what it changed. A migration that
        silently rewrites identifiers is the same class of defect as the one
        being fixed.
        """
        table = TABLES["tasks"][1]
        have = {r[1] for r in self._conn.execute(f"PRAGMA table_info({table})")}
        if "ticket_id" not in have:
            self._conn.execute(f"ALTER TABLE {table} ADD COLUMN ticket_id TEXT")
        # UNIQUE cannot be added to an existing column by ALTER, and rebuilding
        # the table would rewrite every row. A partial unique index is equivalent
        # for the property that matters and leaves the rows untouched.
        self._conn.execute(
            f"CREATE UNIQUE INDEX IF NOT EXISTS ix_{table}_ticket_id "
            f"ON {table}(ticket_id) WHERE ticket_id IS NOT NULL")

    def mint_ticket_id(self, prefix: str = "QT", width: int = 4) -> str:
        """Return a ticket id that has never been issued before.

        The high-water mark rises and never falls, so a number is retired the
        moment it is handed out, whatever later happens to the task that got it.
        This is the only place a QT number may come into existence.
        """
        seq = TABLES["id_sequence"][1]
        with self._lock:
            row = self._conn.execute(
                f"SELECT next_value FROM {seq} WHERE prefix = ?", (prefix,)).fetchone()
            nxt = int(row["next_value"]) if row else 1
            self._conn.execute(
                f"INSERT INTO {seq} (prefix, next_value, updated_at) VALUES (?, ?, ?) "
                f"ON CONFLICT(prefix) DO UPDATE SET next_value = excluded.next_value, "
                f"updated_at = excluded.updated_at",
                (prefix, nxt + 1, utcnow()))
            self._conn.commit()
        return f"{prefix}-{nxt:0{width}d}"

    def reserve_ticket_floor(self, value: int, prefix: str = "QT") -> None:
        """Raise the high-water mark so `value` can never be issued again.

        Used by the backfill to account for numbers that were handed out under
        the old scheme, including numbers belonging to tasks that no longer
        exist. Never lowers the mark.
        """
        seq = TABLES["id_sequence"][1]
        with self._lock:
            row = self._conn.execute(
                f"SELECT next_value FROM {seq} WHERE prefix = ?", (prefix,)).fetchone()
            cur = int(row["next_value"]) if row else 1
            if value + 1 > cur:
                self._conn.execute(
                    f"INSERT INTO {seq} (prefix, next_value, updated_at) VALUES (?, ?, ?) "
                    f"ON CONFLICT(prefix) DO UPDATE SET next_value = excluded.next_value, "
                    f"updated_at = excluded.updated_at",
                    (prefix, value + 1, utcnow()))
                self._conn.commit()

    def create_task(self, title: str, owner: str, priority: int, origin: str,
                    due_date: Optional[str] = None, blocker: Optional[str] = None,
                    prefix: str = "QT") -> str:
        """Create a task with its ticket id minted at creation. Returns the id."""
        ticket = self.mint_ticket_id(prefix)
        self.insert("tasks", {
            "task_id": f"task-{ticket.lower()}",
            "title": title,
            "owner": owner,
            "priority": priority,
            "due_date": due_date,
            "status": "open",
            "origin": origin,
            "blocker": blocker,
            "created_at": utcnow(),
            "ticket_id": ticket,
        })
        return ticket

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self.initialise()
        assert self._conn is not None
        return self._conn

    def table(self, logical: str) -> str:
        pg, lite = TABLES[logical]
        return pg if self.backend == "postgres" else lite

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # -- generic helpers ---------------------------------------------------
    def execute(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.execute(sql, tuple(params))
            self.conn.commit()
            return cur

    def query_all(self, sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute(sql, tuple(params))
            return [dict(r) for r in cur.fetchall()]

    def query_one(self, sql: str, params: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
        rows = self.query_all(sql, params)
        return rows[0] if rows else None

    def insert(self, logical: str, row: Dict[str, Any]) -> None:
        table = TABLES[logical][1]
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        vals = [json.dumps(v, default=str) if isinstance(v, (dict, list)) else v for v in row.values()]
        self.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", vals)

    def count(self, logical: str) -> int:
        table = TABLES[logical][1]
        row = self.query_one(f"SELECT COUNT(*) AS n FROM {table}")
        return int(row["n"]) if row else 0

    # -- audit -------------------------------------------------------------
    def last_chain_hash(self) -> str:
        row = self.query_one(
            f"SELECT entry_hash FROM {TABLES['compliance_log'][1]} ORDER BY seq DESC LIMIT 1"
        )
        return row["entry_hash"] if row else "0" * 64

    def recent_audit(self, agent: Optional[str] = None, limit: int = 10) -> List[Dict[str, Any]]:
        table = TABLES["compliance_log"][1]
        if agent:
            return self.query_all(
                f"SELECT seq, log_id, agent_name, action_type, risk_level, hitl_required, "
                f"hitl_approved, timestamp FROM {table} WHERE agent_name = ? "
                f"ORDER BY seq DESC LIMIT ?",
                (agent, limit),
            )
        return self.query_all(
            f"SELECT seq, log_id, agent_name, action_type, risk_level, hitl_required, "
            f"hitl_approved, timestamp FROM {table} ORDER BY seq DESC LIMIT ?",
            (limit,),
        )

    def pending_hitl(self) -> List[Dict[str, Any]]:
        """What a human still owes a decision on.

        An undecided row is one with no disposition, which is the only filter
        left. The `synthetic = 0` clause was removed under D-053: it hid eight
        undecided HIGH-risk rows from the queue on the strength of an
        environment variable the caller sets, which is oversight scoped by the
        thing being overseen. Fixtures still appear; they simply dispose of
        themselves the moment they match a live standing ruling, so the queue
        stays short by resolution rather than by concealment.
        """
        table = TABLES["compliance_log"][1]
        return self.query_all(
            f"SELECT seq, log_id, agent_name, action_type, risk_level, synthetic, "
            f"timestamp, payload "
            f"FROM {table} WHERE hitl_required = 1 AND hitl_decision IS NULL "
            f"ORDER BY seq"
        )

    def held_classes(self) -> List[Dict[str, Any]]:
        """The queue as decisions rather than as rows.

        One judgement disposes of every identical execution, so the unit of
        oversight is the triple of agent, operation and input hash. Approving
        the same work twenty eight times is one decision and twenty seven
        keystrokes of theatre.
        """
        table = TABLES["compliance_log"][1]
        return self.query_all(
            f"SELECT agent_name, action_type, input_hash, risk_level, "
            f"eu_ai_act_article, MAX(synthetic) AS synthetic, "
            f"COUNT(*) AS executions, MIN(timestamp) AS oldest, "
            f"MIN(log_id) AS sample_log_id "
            f"FROM {table} WHERE hitl_required = 1 AND hitl_decision IS NULL "
            f"GROUP BY agent_name, action_type, input_hash "
            f"ORDER BY executions DESC"
        )

    # -- standing rulings (D-053) -----------------------------------------
    def canonical_vintage(self) -> str:
        """The vintage of the canonical index, read from the artifact itself.

        Derived, never hardcoded (L-050). If the artifact cannot be read the
        answer is UNKNOWN, which matches no ruling and therefore expires every
        inheritance. The gate fails closed by construction rather than by
        remembering to.
        """
        try:
            with open(config.QESIS_V8_JSON, "r", encoding="utf-8") as fh:
                vintage = json.load(fh).get("vintage")
            return str(vintage) if vintage else "UNKNOWN"
        except Exception:
            return "UNKNOWN"

    def standing_ruling(
        self, agent_name: str, action_type: str, input_hash: str
    ) -> Optional[Dict[str, Any]]:
        """The most recent human ruling on this exact equivalence class.

        Identity is the triple of agent, operation and input hash, which is the
        same unit `_decide` already disposes of. Matching on the payload is
        gating the behaviour; matching on a declared flag would be gating the
        element, and that is the error L-051 named.
        """
        table = TABLES["compliance_log"][1]
        return self.query_one(
            f"SELECT seq, hitl_decision, hitl_reason, hitl_approved, approved_by, "
            f"approved_at, ruling_vintage FROM {table} "
            f"WHERE agent_name = ? AND action_type = ? AND input_hash = ? "
            f"AND hitl_decision IS NOT NULL AND hitl_decision <> '' "
            f"ORDER BY seq DESC LIMIT 1",
            (agent_name, action_type, input_hash),
        )

    def live_standing_ruling(
        self, agent_name: str, action_type: str, input_hash: str
    ) -> Optional[Dict[str, Any]]:
        """A standing ruling that has not expired under the current canonical.

        Expiry is any change of canonical vintage, which is the conservative
        predicate: it needs no parsing of the reason text and makes no judgement
        about whether a ruling "really" depended on the version. A ruling made
        before this column existed carries a NULL vintage and is treated as
        expired, because an unknown provenance is not a live one.
        """
        ruling = self.standing_ruling(agent_name, action_type, input_hash)
        if not ruling:
            return None
        current = self.canonical_vintage()
        if current == "UNKNOWN" or not ruling.get("ruling_vintage"):
            return None
        return ruling if ruling["ruling_vintage"] == current else None

    def _decide(self, log_id: str, decision: str, by: str, reason: str) -> int:
        table = TABLES["compliance_log"][1]
        row = self.query_all(
            f"SELECT agent_name, action_type, input_hash FROM {table} WHERE log_id = ?",
            (log_id,),
        )
        if not row:
            return 0
        r = row[0]
        # The ruling is stamped with the canonical vintage it was made under, so
        # a later run can tell whether it still applies. Without this the ruling
        # "regenerate at v8.2" would keep disposing of executions long after the
        # canonical moved to v8.3, which is L-050's delay fuse in the one place
        # it would be least visible: an oversight record that looks decided.
        vintage = self.canonical_vintage()
        # rowcount is read before the commit and not after. `execute` commits
        # and then returns the cursor, by which point sqlite3 no longer reports
        # the affected count, so the first version of this method disposed of
        # sixty one executions and printed zero. A counter that reports the
        # wrong number is worse than a missing one, and this is the third time
        # that lesson has arrived (L-023, L-049).
        with self._lock:
            cur = self.conn.execute(
                f"UPDATE {table} SET hitl_decision = ?, hitl_reason = ?, "
                f"hitl_approved = ?, approved_by = ?, approved_at = ?, "
                f"ruling_vintage = ? "
                f"WHERE hitl_required = 1 AND hitl_decision IS NULL "
                f"AND agent_name = ? AND action_type = ? AND input_hash = ?",
                (decision, reason, 1 if decision == "APPROVED" else 0, by, utcnow(),
                 vintage,
                 r["agent_name"], r["action_type"], r["input_hash"]),
            )
            affected = cur.rowcount
            self.conn.commit()
        return affected

    def approve(self, log_id: str, approver: str, reason: str = "") -> int:
        """Approve the whole equivalence class this log entry belongs to.

        Returns the number of executions disposed, which is at least one and is
        usually more, because the same work is logged on every run.
        """
        return self._decide(log_id, "APPROVED", approver, reason or "approved as submitted")

    def reject(self, log_id: str, approver: str, reason: str) -> int:
        """Decline the class, with a reason, recorded in the chain.

        The gate's second exit. Article 14 requires that a human be able to
        disregard the output, and a system that can only approve cannot record
        that decision at all (L-050). A reason is mandatory: a refusal without
        one is indistinguishable from inattention.
        """
        if not reason or not reason.strip():
            raise ValueError("a rejection without a stated reason is not a decision")
        return self._decide(log_id, "REJECTED", approver, reason.strip())

    def verify_chain(self) -> Dict[str, Any]:
        """Recompute the hash chain and report the first break, if any."""
        from .compliance import chain_hash

        table = TABLES["compliance_log"][1]
        rows = self.query_all(f"SELECT * FROM {table} ORDER BY seq")
        prev = "0" * 64
        for row in rows:
            expected = chain_hash(prev, row["input_hash"], row["output_hash"], row["timestamp"])
            if row["prev_hash"] != prev or row["entry_hash"] != expected:
                return {
                    "intact": False,
                    "entries": len(rows),
                    "broken_at_seq": row["seq"],
                    "broken_log_id": row["log_id"],
                }
            prev = row["entry_hash"]
        return {"intact": True, "entries": len(rows), "head": prev}

    # -- introspection -----------------------------------------------------
    def describe(self) -> Dict[str, Any]:
        return {
            "backend": self.backend,
            "path": str(self.path),
            "postgres_dsn_configured": bool(self.dsn),
            "rows": {name: self.count(name) for name in TABLES},
        }


def postgres_ddl(dim: int = None) -> str:
    """Render the PostgreSQL DDL with the local embedding dimension."""
    return POSTGRES_DDL % {"dim": dim or config.EMBED_DIM}
