"""QESIS+ agent ecosystem: package root.

Import order matters: `config` resolves paths at import time, `store` opens no
connection until `set_up`, `compliance` binds the gate to the store, `runtime`
composes both into the agent contract. Importing this package must therefore be
free of side effects beyond path resolution, so a broken environment fails at
`import qesis_agents` with a clear message rather than three layers deep inside
an agent run.

Registered assets: QES-A0054 (config), QES-A0055 (runtime), QES-A0056 (store),
QES-A0057 (compliance), QES-A0058 (this file). Decision: D-025, 2026-07-28.
"""
from __future__ import annotations

__version__ = "1.0.0"
__decision__ = "D-025"

from . import config
from .store import QesisStore, utcnow, postgres_ddl
from .compliance import (
    ComplianceGate,
    sha256_json,
    sha256_file,
    chain_hash,
    did_for,
    validate_provenance,
    validate_ranges,
    scan_for_injection,
)
from .runtime import (
    BaseQesisAgent,
    AgentTask,
    AgentResult,
    RunnableConfig,
    QesisAgentError,
    GateBlockedError,
    ProvenanceError,
    TaskNotFoundError,
    error_wrapper,
    load_agent,
    to_json,
)

__all__ = [
    "config",
    "QesisStore",
    "utcnow",
    "postgres_ddl",
    "ComplianceGate",
    "sha256_json",
    "sha256_file",
    "chain_hash",
    "did_for",
    "validate_provenance",
    "validate_ranges",
    "scan_for_injection",
    "BaseQesisAgent",
    "AgentTask",
    "AgentResult",
    "RunnableConfig",
    "QesisAgentError",
    "GateBlockedError",
    "ProvenanceError",
    "TaskNotFoundError",
    "error_wrapper",
    "load_agent",
    "to_json",
    "__version__",
    "__decision__",
]
