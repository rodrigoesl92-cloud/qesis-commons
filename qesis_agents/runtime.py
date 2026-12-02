"""Agent Runtime contract for QESIS+ agents.

Implements the deployable-class template from `create-a-custom-agent.md`:
`__init__` carries configuration only and stays pickle-able, `set_up` opens
connections, `query` returns one result, `stream_query` yields chunks, and
`register_operations` declares the surface. Errors come back as structured
JSON rather than tracebacks.

Two deviations from the reference document, both deliberate:

1. The reference builds a LangGraph ReAct loop against Vertex AI. This runtime
   is sovereign by requirement, so the default execution path is deterministic
   local computation over the real corpus. The reasoning layer plugs in above
   it (Claude as orchestrator, or any MCP client) rather than being welded in.
2. `error_wrapper` in the reference calls `getattr(err, 'code')` with no
   default, which raises AttributeError for every standard exception and
   converts a handled error into an unhandled one. Fixed here.
"""
from __future__ import annotations

import json
import time
import traceback
from functools import wraps
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, TypedDict

from . import config


# ── Error handling ─────────────────────────────────────────────────────────
class QesisAgentError(Exception):
    """Base for errors that carry an HTTP-shaped status code."""

    code = 500

    def __init__(self, message: str, code: Optional[int] = None):
        self.error = message
        if code is not None:
            self.code = code
        super().__init__(message)


class GateBlockedError(QesisAgentError):
    """SENTINEL refused. 409: the request is well formed but conflicts with the gate."""

    code = 409


class ProvenanceError(QesisAgentError):
    """A fact arrived without its origin. 422."""

    code = 422


class TaskNotFoundError(QesisAgentError):
    code = 404


def error_wrapper(func: Callable) -> Callable:
    """Return structured JSON on failure instead of raising into the transport."""

    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as err:  # noqa: BLE001 - the boundary is the point
            code = getattr(err, "code", 500)
            message = getattr(err, "error", None) or str(err) or err.__class__.__name__
            return {
                "error": {
                    "code": code,
                    "message": f"Invocation error in '{func.__name__}': {message}",
                    "type": err.__class__.__name__,
                    "trace": traceback.format_exc(limit=4).splitlines()[-3:],
                }
            }

    return wrapper


# ── Typed payloads ─────────────────────────────────────────────────────────
class RunnableConfig(TypedDict, total=False):
    metadata: Dict[str, Any]
    configurable: Dict[str, Any]


class AgentTask(TypedDict, total=False):
    """One unit of work handed to an agent."""

    task: str                      # the operation name, e.g. "refresh_audit"
    params: Dict[str, Any]         # operation arguments
    requested_by: str              # who ordered it (default: "orchestrator")
    risk: str                      # LOW | MEDIUM | HIGH | CRITICAL


class AgentResult(TypedDict, total=False):
    agent: str
    task: str
    status: str                    # OK | GATE_BLOCKED_WAITING_HUMAN | ERROR
    result: Dict[str, Any]
    provenance: List[Dict[str, Any]]
    audit: Dict[str, Any]
    elapsed_ms: int


# ── Base agent ─────────────────────────────────────────────────────────────
class BaseQesisAgent:
    """Deployable agent template.

    Subclasses declare NAME, MANDATE and OPERATIONS, and implement one
    `op_<name>` method per operation. Everything else (doctrine loading,
    audit logging, human-oversight gating, streaming) is inherited.
    """

    NAME: str = "BASE"
    MANDATE: str = ""
    OPERATIONS: Sequence[str] = ()
    #: operations whose output must not reach the public without a human
    HIGH_RISK_OPERATIONS: Sequence[str] = ()
    #: operations that modify source code in the working tree. Branch scope
    #: applies to these and only these. Currently empty: no agent edits source,
    #: and the day one does, it belongs on a feature branch.
    REPO_WRITING_OPERATIONS: Sequence[str] = ()

    def __init__(
        self,
        model: str = "claude-opus-5",
        tools: Optional[Sequence[Callable]] = None,
        project: str = "sovereign-boundary-project",
        location: str = "europe-west1",
        ops_db: Optional[str] = None,
        strict: Optional[bool] = None,
    ):
        # Configuration only. No clients, no file handles: the object has to
        # survive pickling to be deployable.
        self.model_name = model
        self.tools = list(tools or [])
        self.project = project
        self.location = location
        self.ops_db = ops_db or str(config.OPS_DB)
        self.strict = config.STRICT_MODE if strict is None else strict
        self._ready = False

    # -- lifecycle ---------------------------------------------------------
    def set_up(self) -> None:
        """Open the store, load doctrine, warm the retriever."""
        from .store import QesisStore
        from .rag import Retriever

        self.store = QesisStore(self.ops_db)
        self.store.initialise()
        self.retriever = Retriever(self.store)
        self.doctrine = self._load_doctrine()
        self._ready = True

    def _load_doctrine(self) -> Dict[str, str]:
        """Every agent reads the ledger before acting. That is the standing rule."""
        out: Dict[str, str] = {}
        for key, path in (
            ("lessons", config.LESSONS_LEDGER),
            ("writing_style", config.WRITING_STYLE),
            ("operations_manual", config.OPERATIONS_MANUAL),
        ):
            try:
                out[key] = path.read_text(encoding="utf-8")
            except OSError:
                out[key] = ""
        try:
            out["mandate_file"] = (config.AGENT_DEFS / f"{self.NAME.lower()}.md").read_text(
                encoding="utf-8"
            )
        except OSError:
            out["mandate_file"] = ""
        return out

    def _require_ready(self) -> None:
        if not self._ready:
            raise QesisAgentError(
                f"{self.NAME}.set_up() was never called; the agent has no store.", code=503
            )

    # -- risk -------------------------------------------------------------
    def assess_risk(self, task: str, params: Dict[str, Any]) -> str:
        """EU AI Act Art. 9: score risk before the operation runs, not after."""
        if task in self.HIGH_RISK_OPERATIONS:
            return "HIGH"
        if params.get("publish") or params.get("external"):
            return "HIGH"
        return "MEDIUM" if params else "LOW"

    # -- the contract ------------------------------------------------------
    @error_wrapper
    def query(self, **kwargs: Any) -> Dict[str, Any]:
        """Run one operation to completion and return the full result.

        Args:
            task: operation name, one of `self.OPERATIONS`.
            params: operation arguments.
            requested_by: identity of the caller, recorded in the audit trail.

        Returns:
            An AgentResult dict. On a high-risk operation the status is
            GATE_BLOCKED_WAITING_HUMAN and the payload is held for approval.
        """
        self._require_ready()
        task = kwargs.get("task") or kwargs.get("input") or ""
        params = kwargs.get("params") or {}
        requested_by = kwargs.get("requested_by", "orchestrator")

        if task not in self.OPERATIONS:
            raise TaskNotFoundError(
                f"{self.NAME} has no operation '{task}'. Available: {list(self.OPERATIONS)}"
            )

        # Decision 5. The kill switch and the privilege ceiling are checked
        # before anything executes, not after. A control evaluated after the
        # side effect is a log entry, not a control.
        #
        # Branch scope is deliberately NOT applied here. It governs writes to
        # source code, and no agent operation edits source. Applying it to
        # every high-risk operation conflated "high risk" with "writes to the
        # repository": HERALD drafting and COUNSEL triage are high risk because
        # their output reaches people, not because they touch git, and gating
        # them on branch name blocked two acceptance tests for no safety gain.
        # The git boundary is guarded by the pre-push hook, which is where a
        # branch rule belongs.
        from . import guardrails

        guardrails.enforce(task, writes=task in self.REPO_WRITING_OPERATIONS)

        from .compliance import ComplianceGate

        gate = ComplianceGate(self.store, strict=self.strict)
        risk = kwargs.get("risk") or self.assess_risk(task, params)
        started = time.perf_counter()

        handler = getattr(self, f"op_{task}")
        payload = handler(**params) if params else handler()

        elapsed = int((time.perf_counter() - started) * 1000)
        provenance = payload.pop("_provenance", []) if isinstance(payload, dict) else []
        verdict = gate.record(
            agent_name=self.NAME,
            action_type=task,
            input_payload={"task": task, "params": params, "requested_by": requested_by},
            output_payload=payload,
            risk_assessment=risk,
            provenance=provenance,
        )

        return {
            "agent": self.NAME,
            "task": task,
            "status": verdict["status"],
            "result": payload,
            "provenance": provenance,
            "audit": verdict["audit_record"],
            "elapsed_ms": elapsed,
        }

    @error_wrapper
    def stream_query(self, **kwargs: Any) -> Iterable[Dict[str, Any]]:
        """Same work as `query`, emitted as progress chunks.

        Yields a start chunk, one chunk per internal step where the operation
        reports them, and a final chunk carrying the full AgentResult.
        """
        self._require_ready()
        task = kwargs.get("task") or ""
        yield {"agent": self.NAME, "phase": "start", "task": task}
        result = self.query(**kwargs)
        for step in (result.get("result", {}) or {}).get("steps", []) if isinstance(result, dict) else []:
            yield {"agent": self.NAME, "phase": "step", "detail": step}
        yield {"agent": self.NAME, "phase": "final", "result": result}

    def get_state(self, config_: Optional[RunnableConfig] = None) -> Dict[str, Any]:
        """Current agent state: readiness, operations, and its audit tail."""
        self._require_ready()
        return {
            "agent": self.NAME,
            "mandate": self.MANDATE,
            "operations": list(self.OPERATIONS),
            "high_risk_operations": list(self.HIGH_RISK_OPERATIONS),
            "strict_mode": self.strict,
            "store": self.store.describe(),
            "recent_audit": self.store.recent_audit(self.NAME, limit=5),
        }

    def register_operations(self) -> Dict[str, List[str]]:
        return {
            "": ["query", "get_state"],
            "stream": ["stream_query"],
        }

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<{self.NAME} ops={len(self.OPERATIONS)} ready={self._ready}>"


def load_agent(name: str, **kwargs: Any) -> BaseQesisAgent:
    """Instantiate and set up one agent by name."""
    from .agents import REGISTRY

    key = name.upper()
    if key not in REGISTRY:
        raise TaskNotFoundError(f"Unknown agent '{name}'. Known: {sorted(REGISTRY)}")
    agent = REGISTRY[key](**kwargs)
    agent.set_up()
    return agent


def to_json(obj: Any) -> str:
    return json.dumps(obj, indent=1, ensure_ascii=False, default=str)
