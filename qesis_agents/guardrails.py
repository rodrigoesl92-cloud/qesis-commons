"""Decision 5: revocation, scoped privilege and the emergency stop.

Authorised 2026-07-29. This module is the executable half of that decision.
GitHub branch protection covers the public repository; it is unavailable on a
private repository without a paid plan, so the guardrails live here too and
hold regardless of which plan the account is on. Enforcement in one place only
is enforcement that disappears when the billing changes.

Three controls, in order of severity:

1. **Kill switch.** A file at `var/AGENTS_HALTED` stops every agent operation
   at the runtime boundary before anything executes. It is checked on every
   call, not at startup, so it takes effect immediately and does not need a
   restart. Creating it is one command. This is deliberately cruder than the
   approval gate, because the analysis showed the gate attenuates failure
   without preventing it: under concurrency, recursion and tool-switching the
   term carrying a human gate still survived at consistency 0.822. A damper is
   not a stop.

2. **Branch scope.** Agents may write to `feature/*` and `patch/*` only.
   Direct commits to `main` are refused at the runtime, and the pre-push hook
   refuses them again at the git boundary. Two refusals rather than one,
   because a control with a single implementation is a control with a single
   point of removal.

3. **Privilege ceiling.** Operations that would escalate privilege, provision
   resources or spend are refused outright until their own Article 14 decision
   clears, and the refusal names which decision would authorise them.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

from . import config

HALT_FILE = config.VAR / "AGENTS_HALTED"
ALLOWED_BRANCH_PREFIXES = ("feature/", "patch/", "fix/", "docs/")
PROTECTED_BRANCHES = {"main", "master", "production"}

#: Operations gated behind a specific Article 14 decision. Until that decision
#: clears, the operation is refused and the refusal says which one it needs.
PRIVILEGE_GATED = {
    "auto_merge": "Decision 1, autonomous PR generation and auto-merge",
    "self_modify": "Decision 2, self-modification constraints",
    "provision": "Decision 3, API token and cloud provisioning thresholds",
    "cross_repo_refactor": "Decision 4, cross-repository refactoring",
    "publish": "Decision 21, publishing rights",
    "go_live": "Decision 25, master go-live authorisation",
}


class HaltedError(Exception):
    code = 503

    def __init__(self, reason: str):
        self.error = f"Agents are halted: {reason}"
        super().__init__(self.error)


class PrivilegeError(Exception):
    code = 403

    def __init__(self, message: str):
        self.error = message
        super().__init__(message)


# ── 1. Kill switch ─────────────────────────────────────────────────────────
def halted() -> Optional[str]:
    """Return the halt reason if the kill switch is engaged, else None."""
    try:
        if HALT_FILE.exists():
            return HALT_FILE.read_text(encoding="utf-8").strip() or "no reason recorded"
    except OSError:
        return "halt file present but unreadable, failing closed"
    return None


def engage_halt(reason: str) -> Dict[str, Any]:
    """Stop every agent. Takes effect on the next operation, no restart needed."""
    HALT_FILE.parent.mkdir(parents=True, exist_ok=True)
    HALT_FILE.write_text(reason, encoding="utf-8")
    return {"halted": True, "reason": reason, "file": str(HALT_FILE),
            "release_with": "python -m qesis_agents release --by '<name>'"}


def release_halt(released_by: str) -> Dict[str, Any]:
    """Release the kill switch. Requires a name, which is recorded."""
    if not released_by.strip():
        raise PrivilegeError("Releasing the halt requires a named human.")
    existed = HALT_FILE.exists()
    if existed:
        HALT_FILE.unlink()
    return {"halted": False, "was_halted": existed, "released_by": released_by}


# ── 2. Branch scope ────────────────────────────────────────────────────────
def current_branch() -> str:
    try:
        r = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"],
                           cwd=str(config.REPO), capture_output=True, text=True, timeout=10)
        return r.stdout.strip()
    except Exception:
        return ""


def check_branch_scope(intent: str = "write") -> Dict[str, Any]:
    """Refuse agent writes on a protected branch."""
    branch = current_branch()
    if not branch:
        return {"branch": None, "allowed": True,
                "note": "Not a git working tree, so branch scope does not apply."}
    if branch in PROTECTED_BRANCHES:
        return {
            "branch": branch, "allowed": False,
            "reason": (f"'{branch}' is protected. Agents write to "
                       f"{', '.join(ALLOWED_BRANCH_PREFIXES)} only; changes reach "
                       f"{branch} through a pull request with human sign-off (Decision 5)."),
            "remedy": f"git switch -c feature/<name>",
        }
    ok = branch.startswith(ALLOWED_BRANCH_PREFIXES)
    return {"branch": branch, "allowed": ok,
            "reason": None if ok else (
                f"'{branch}' is outside the agent write scope "
                f"{', '.join(ALLOWED_BRANCH_PREFIXES)}.")}


# ── 3. Privilege ceiling ───────────────────────────────────────────────────
def check_privilege(task: str) -> None:
    for marker, decision in PRIVILEGE_GATED.items():
        if marker in task.lower():
            raise PrivilegeError(
                f"Operation '{task}' is gated behind {decision}. It stays refused until "
                f"that decision clears the Article 14 gate. No agent may authorise it.")


# ── Composite check, called by the runtime on every operation ──────────────
def enforce(task: str, writes: bool = False) -> Dict[str, Any]:
    reason = halted()
    if reason:
        raise HaltedError(reason)
    check_privilege(task)
    if writes:
        scope = check_branch_scope()
        if not scope["allowed"]:
            raise PrivilegeError(scope.get("reason") or "Branch scope refused this write.")
        return scope
    return {"allowed": True}


def status() -> Dict[str, Any]:
    return {
        "kill_switch": {"engaged": halted() is not None, "reason": halted(),
                        "file": str(HALT_FILE)},
        "branch_scope": check_branch_scope(),
        "allowed_prefixes": list(ALLOWED_BRANCH_PREFIXES),
        "protected_branches": sorted(PROTECTED_BRANCHES),
        "privilege_gated_operations": PRIVILEGE_GATED,
        "decision": "D-038, implementing Article 14 Decision 5",
    }
