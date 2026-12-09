"""Paths, environment and constants for the QESIS+ agent ecosystem.

Every path resolves at import time so a failure is loud and immediate rather
than surfacing three layers deep inside an agent run.

Placement rule (L-001, L-013): anything the agents WRITE lives outside
OneDrive. The cloud-sync folder dehydrated the SQLite binary to zero bytes
once already; the operational database does not go back there.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# ── Roots ──────────────────────────────────────────────────────────────────
REPO = Path(__file__).resolve().parent.parent

_thesis_default = (
    str(REPO.parent / "qesis-thesis")
    if sys.platform == "darwin"
    else str(REPO.parent / "qesis-thesis")
)

THESIS = Path(os.environ.get("QESIS_THESIS_ROOT", _thesis_default))
QESIS_MCP = Path(os.environ.get("QESIS_MCP_ROOT", str(REPO.parent / "qesis-mcp")))

# ── Read side: the corpus the agents reason over ───────────────────────────
if (THESIS / "_GOVERNANCE").is_dir():
    GOVERNANCE = THESIS / "_GOVERNANCE"
elif (REPO / "governance").is_dir():
    GOVERNANCE = REPO / "governance"
else:
    GOVERNANCE = THESIS / "_GOVERNANCE"

DATABASE_DIR = THESIS / "_DATABASE"
CSV_EXPORTS = DATABASE_DIR / "csv_exports"
LEGACY_SQLITE = DATABASE_DIR / "qesis.sqlite"          # 0 bytes since 2026-07-28 (L-013)
ASSET_REGISTER = GOVERNANCE / "ASSET_REGISTER.csv"
PROVENANCE_MANIFEST = GOVERNANCE / "PROVENANCE_MANIFEST.csv"
DECISION_LOG = GOVERNANCE / "DECISION_LOG.md"
RISK_REGISTER = GOVERNANCE / "RISK_REGISTER.md"
AI_POLICY = GOVERNANCE / "AI_POLICY.md"
REFRESH_SCHEDULE = CSV_EXPORTS / "_refresh_schedule.csv"
SOURCES_CSV = CSV_EXPORTS / "_sources.csv"
QESIS_V8_JSON = QESIS_MCP / "data" / "qesis_v8.json"

# ── Doctrine: read at the start of every agent run ─────────────────────────
OPS = REPO / "ops"
AGENT_DEFS = REPO / "agents"
LESSONS_LEDGER = OPS / "LESSONS_LEDGER.md"
WRITING_STYLE = OPS / "WRITING_STYLE.md"
OPERATIONS_MANUAL = OPS / "OPERATIONS_MANUAL.md"
MONETIZATION_PLAYBOOK = OPS / "MONETIZATION_PLAYBOOK.md"
ACCEPTANCE_TESTS = OPS / "AGENT_ACCEPTANCE_TESTS.md"
KPI_TABLE = OPS / "KPI_TABLE.csv"

# ── Write side: everything the ecosystem produces ──────────────────────────
VAR = REPO / "var"                                     # outside OneDrive on purpose
OPS_DB = Path(os.environ.get("QESIS_OPS_DB", str(VAR / "qesis_ops.sqlite")))
# The rebuilt analytical database (D-027): 45 tables, 2,555 rows, sourced from
# the versioned CSV layer with per-table SHA-256. Agents read it; they never
# write to it. The write path is OPS_DB.
DATA_DB = Path(os.environ.get("QESIS_DATA_DB", str(VAR / "qesis.sqlite")))
RAG_INDEX = VAR / "rag_index.json"
REPORTS = OPS / "reports"
ANALYSIS = OPS / "analysis"
LEADS = OPS / "leads"
TASKS = OPS / "tasks"
CONTENT = OPS / "content"
DESIGN = REPO / "design"

for _d in (VAR, REPORTS, ANALYSIS, LEADS, TASKS, CONTENT, DESIGN):
    _d.mkdir(parents=True, exist_ok=True)

# ── Optional hybrid back ends ──────────────────────────────────────────────
POSTGRES_DSN = os.environ.get("POSTGRES_CONNECTION_STRING", "").strip()
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
EMBED_MODEL = os.environ.get("QESIS_EMBED_MODEL", "nomic-embed-text")
# nomic-embed-text is 768d. The strategy PDF specifies vector(1536), which is
# an OpenAI ada dimension and does not match the sovereign local model.
# 768 wins: the whole point is that inference stays on this machine.
EMBED_DIM = int(os.environ.get("QESIS_EMBED_DIM", "768"))

STRICT_MODE = os.environ.get("EU_AI_ACT_STRICT_MODE", "true").lower() in {"1", "true", "yes"}

# ── Domain constants ───────────────────────────────────────────────────────
AXES = ["WSE", "CSE", "REE", "FPE", "ODI", "RGD", "ESE"]  # RGD renamed from CRD under D-049 (v8.3)
AXIS_NAMES = {
    "WSE": "Water Stress Exposure",
    "CSE": "Cable Stress Exposure",
    "REE": "Rare Earth Element Stress",
    "FPE": "Foreign Platform Exposure",
    "ODI": "Operator Dependency Index",
    "RGD": "Region Density",
    "ESE": "Electricity Stress Exposure",
}
BIG_COVERAGE_GATE = 0.75          # below this a country is not ranked (D-007)
FSQCA_CONSISTENCY_FLOOR = 0.75    # schema CHECK constraint in the compliance DDL
DID_METHOD = "did:qesis:berlin"
def _read_vintage() -> str:
    """The vintage the canonical index actually carries.

    This was a hardcoded "v8.0" while the index had moved to v8.2, so every
    consumer that fell back to the constant reported a version that had not
    existed for two releases. A constant that names a moving value is a defect
    with a delay fuse: correct on the day it is written, wrong on the next
    release, and silent in between. Derived here, with the literal kept only as
    a last resort for when the index is unreadable (D-051).
    """
    try:
        import json as _json
        return _json.loads(QESIS_V8_JSON.read_text(encoding="utf-8"))["vintage"]
    except Exception:
        return "v8.2 (2026-07)"


CANONICAL_VINTAGE = _read_vintage()

AGENT_NAMES = ["SCOUT", "SENTINEL", "ANALYST", "ARCHITECT", "HERALD", "COUNSEL"]

# EU AI Act articles the ecosystem claims conformity work against.
EU_AI_ACT_ARTICLES = {
    "art_9": "Art. 9 (Risk management)",
    "art_10": "Art. 10 (Data governance)",
    "art_11": "Art. 11 + Annex IV (Technical documentation)",
    "art_12": "Art. 12 (Record-keeping)",
    "art_14": "Art. 14 (Human oversight)",
}
ISO_42001_CONTROLS = {
    "A.6.1": "Data quality and provenance",
    "A.6.2": "Risk assessment of AI systems",
    "A.8.2": "Traceability of AI system decisions",
    "A.9.3": "Human oversight and intervention",
}
