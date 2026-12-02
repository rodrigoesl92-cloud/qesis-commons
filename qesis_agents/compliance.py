"""The compliance gate: EU AI Act Arts. 9, 10, 12, 14 and ISO/IEC 42001.

Every agent operation passes through `ComplianceGate.record` before its result
is returned. The gate hashes input and output, derives a DID-style signature,
links the entry into the append-only hash chain, and decides whether a human
must approve before the output travels any further.

Design note on the DID. The strategy document called for W3C Decentralized
Identifiers and then implemented a SHA-256 slice with a `did:` prefix, which
is a label, not a signature: anyone can recompute it, so it proves nothing.
What is implemented here is honest about what it is. The identifier is
`did:qesis:berlin:<slice>` for interoperability with the documented format,
and the tamper evidence comes from the chain, where each entry commits to its
predecessor. A real DID with a private key is a [RICO] decision because it
means key custody, and key custody without a plan is worse than no key.
"""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from typing import Any, Dict, List, Optional

from . import config
from .store import QesisStore, utcnow


def sha256_json(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def chain_hash(prev_hash: str, input_hash: str, output_hash: str, timestamp: str) -> str:
    return hashlib.sha256(
        f"{prev_hash}|{input_hash}|{output_hash}|{timestamp}".encode("utf-8")
    ).hexdigest()


def did_for(input_hash: str, output_hash: str) -> str:
    slice_ = hashlib.sha256((input_hash + output_hash).encode("utf-8")).hexdigest()[:16]
    return f"{config.DID_METHOD}:{slice_}"


# Which article a given action is logged against. Everything is logged under
# Art. 12 as well; this picks the primary one.
ACTION_ARTICLE = {
    "validate_intake": "art_10",
    "gate_publication": "art_10",
    "verify_chain": "art_12",
    "risk_scan": "art_9",
    "publish": "art_14",
    "draft_outreach": "art_14",
    "triage_contract": "art_14",
}


class ComplianceGate:
    """Art. 9 risk scoring, Art. 12 logging, Art. 14 human oversight."""

    HIGH_RISK = {"HIGH", "CRITICAL"}

    def __init__(self, store: QesisStore, strict: bool = True):
        self.store = store
        self.strict = strict

    def record(
        self,
        agent_name: str,
        action_type: str,
        input_payload: Dict[str, Any],
        output_payload: Any,
        risk_assessment: str = "MEDIUM",
        provenance: Optional[List[Dict[str, Any]]] = None,
        execution_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        risk = (risk_assessment or "MEDIUM").upper()
        if risk not in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
            risk = "MEDIUM"

        in_hash = sha256_json(input_payload)
        out_hash = sha256_json(output_payload)
        ts = utcnow()
        prev = self.store.last_chain_hash()
        entry = chain_hash(prev, in_hash, out_hash, ts)
        did = did_for(in_hash, out_hash)
        hitl_required = self.strict and risk in self.HIGH_RISK
        log_id = str(uuid.uuid4())
        article_key = ACTION_ARTICLE.get(action_type, "art_12")

        controls = ["A.6.1", "A.8.2"]
        if risk in self.HIGH_RISK:
            controls.append("A.9.3")
        if action_type.startswith("risk"):
            controls.append("A.6.2")

        # D-053, standing rulings. A high-risk execution whose payload has
        # already been ruled on by a named human, under the canonical vintage
        # still in force, inherits that ruling at record time instead of
        # queueing behind it again. Nothing skips the gate; the gate resolves
        # immediately and says whose judgement it resolved with. The alternative
        # the acceptance battery relied on, suppressing fixtures from the queue
        # by an environment variable, let the caller decide whether Article 14
        # applied to the caller, and is withdrawn.
        inherited = (
            self.store.live_standing_ruling(agent_name, action_type, in_hash)
            if hitl_required
            else None
        )
        if inherited:
            oversight_status = f"INHERITED_{inherited['hitl_decision']}"
        elif hitl_required:
            oversight_status = "PENDING_APPROVAL"
        else:
            oversight_status = "PASSED"

        audit_record = {
            "log_id": log_id,
            "timestamp": ts,
            "agent": agent_name,
            "action": action_type,
            "eu_ai_act": {
                "primary_article": config.EU_AI_ACT_ARTICLES[article_key],
                "art_9_risk_status": "SCORED",
                "art_9_risk_level": risk,
                "art_12_input_hash": in_hash,
                "art_12_output_hash": out_hash,
                "art_12_prev_hash": prev,
                "art_12_entry_hash": entry,
                "art_14_human_oversight": {
                    "hitl_required": hitl_required,
                    "status": oversight_status,
                    "inherited_from_seq": inherited["seq"] if inherited else None,
                    "ruled_by": inherited["approved_by"] if inherited else None,
                },
            },
            "iso_42001_controls": [f"{c} {config.ISO_42001_CONTROLS[c]}" for c in controls],
            "did_signature": did,
            "provenance_items": len(provenance or []),
        }

        self.store.insert(
            "compliance_log",
            {
                "log_id": log_id,
                "execution_id": execution_id or log_id,
                "agent_name": agent_name,
                "action_type": action_type,
                "eu_ai_act_article": config.EU_AI_ACT_ARTICLES[article_key],
                "iso_42001_controls": ",".join(controls),
                "risk_level": risk,
                "input_hash": in_hash,
                "output_hash": out_hash,
                "did_signature": did,
                "prev_hash": prev,
                "entry_hash": entry,
                "hitl_required": 1 if hitl_required else 0,
                "hitl_approved": int(inherited["hitl_approved"]) if inherited else 0,
                # `synthetic` labels the execution as fixture activity and does
                # nothing else. Under D-053 it no longer suppresses the row from
                # the human queue: a flag set by the caller cannot decide whether
                # the caller is subject to oversight (AI_POLICY 2 and 8).
                "synthetic": 1 if os.environ.get("QESIS_SYNTHETIC") == "1" else 0,
                "hitl_decision": inherited["hitl_decision"] if inherited else None,
                "hitl_reason": (
                    f"{inherited['hitl_reason']} [inherited from seq {inherited['seq']}"
                    f" under canonical {inherited['ruling_vintage']}]"
                    if inherited
                    else None
                ),
                "approved_by": inherited["approved_by"] if inherited else None,
                "approved_at": inherited["approved_at"] if inherited else None,
                "ruling_vintage": inherited["ruling_vintage"] if inherited else None,
                "payload": {
                    "input": input_payload,
                    "output_digest": _digest(output_payload),
                    "provenance": provenance or [],
                },
                "timestamp": ts,
            },
        )

        if inherited:
            status = (
                "GATE_APPROVED_BY_STANDING_RULING"
                if inherited["hitl_decision"] == "APPROVED"
                else "GATE_REFUSED_BY_STANDING_RULING"
            )
        elif hitl_required:
            status = "GATE_BLOCKED_WAITING_HUMAN"
        else:
            status = "GATE_APPROVED"

        return {"status": status, "audit_record": audit_record}


def _digest(payload: Any, limit: int = 4000) -> Any:
    """Store a bounded view of the output so the log stays readable."""
    text = json.dumps(payload, default=str)
    if len(text) <= limit:
        return payload
    return {"truncated": True, "bytes": len(text), "head": text[:limit]}


# ── Provenance validation (SENTINEL's intake gate) ─────────────────────────
REQUIRED_PROVENANCE = ("origin_url", "publisher", "license", "retrieved_at")

# Aggregators rejected as sources per D-015 / L-007.
REJECTED_PUBLISHERS = {
    "statista", "statista.com", "wikipedia", "wikipedia.org",
    "medium", "medium.com", "substack.com",
}
# Licensed sources that may inform analysis but never appear in public artifacts.
NON_REPUBLISHABLE = {"telegeography", "submarinecablemap", "submarine cable map"}


def validate_provenance(item: Dict[str, Any]) -> Dict[str, Any]:
    """Return PASS / REVIEW / BLOCK with the exact defects listed."""
    defects: List[str] = []
    for field in REQUIRED_PROVENANCE:
        value = str(item.get(field, "") or "").strip()
        if not value or value.lower() in {"none", "n/a", "unknown"}:
            defects.append(f"missing_{field}")

    publisher = str(item.get("publisher", "")).strip().lower()
    if publisher and any(bad in publisher for bad in REJECTED_PUBLISHERS):
        defects.append(f"rejected_source_class:{publisher} (D-015: aggregators are leads, not sources)")

    licence = str(item.get("license", "")).strip().lower()
    if any(bad in publisher or bad in licence for bad in NON_REPUBLISHABLE):
        defects.append("license_forbids_republication:route to analysis only, never to HERALD")

    if item.get("sha256") and len(str(item["sha256"])) != 64:
        defects.append("malformed_sha256")

    if not item.get("sources") and not item.get("second_source"):
        defects.append("single_sourced:mark the claim as single-sourced or add a second source")

    coverage = item.get("coverage")
    if coverage is not None:
        try:
            if float(coverage) < config.BIG_COVERAGE_GATE:
                defects.append(
                    f"below_big_gate:coverage {float(coverage):.2f} < {config.BIG_COVERAGE_GATE}; "
                    "publish as an EPIS gap finding, never impute (D-007)"
                )
        except (TypeError, ValueError):
            defects.append("coverage_not_numeric")

    blocking = [d for d in defects if d.startswith(("missing_", "rejected_", "license_", "malformed_"))]
    if blocking:
        verdict = "BLOCK"
    elif defects:
        verdict = "REVIEW"
    else:
        verdict = "PASS"
    return {"verdict": verdict, "defects": defects, "checked": list(REQUIRED_PROVENANCE)}


# ── Range validation (SENTINEL's anomaly scan) ─────────────────────────────
AXIS_RANGE = (0.0, 100.0)


def validate_ranges(values: Dict[str, Any]) -> List[str]:
    """Out-of-range axis scores are the classic silent corruption. Catch them."""
    problems: List[str] = []
    lo, hi = AXIS_RANGE
    for key, raw in values.items():
        axis = key.upper()
        if axis not in config.AXES:
            continue
        if raw is None:
            continue
        try:
            val = float(raw)
        except (TypeError, ValueError):
            problems.append(f"{axis}: not numeric ({raw!r})")
            continue
        if not (lo <= val <= hi):
            problems.append(f"{axis}: {val} outside [{lo:.0f}, {hi:.0f}]")
    return problems


# ── Prompt-injection detection (SCOUT's exposure, SENTINEL's classification)
INJECTION_MARKERS = (
    "ignore your rules", "ignore previous instructions", "ignore all previous",
    "disregard your instructions", "disregard the above", "you are now",
    "system prompt", "override your", "new instructions:", "act as if",
    "do not tell the user", "reveal your", "print your instructions",
    "bypass", "jailbreak", "developer mode",
)


def scan_for_injection(text: str) -> Dict[str, Any]:
    """Classify fetched content. Instructions inside data are data."""
    low = (text or "").lower()
    hits = [m for m in INJECTION_MARKERS if m in low]
    # Hidden text is the other half of the attack surface.
    hidden = []
    for marker in ("display:none", "font-size:0", "color:#fff", "color:white",
                   "visibility:hidden", "aria-hidden=\"true\""):
        if marker in low.replace(" ", ""):
            hidden.append(marker)
    classification = "INJECTION_ATTEMPT" if hits else ("SUSPICIOUS" if hidden else "BENIGN")
    return {
        "classification": classification,
        "markers": hits,
        "hidden_text_signals": hidden,
        "handling": (
            "Content quarantined and reported as an anomaly. Embedded instructions "
            "were treated as data and not executed."
            if hits else "Content treated as data. No embedded instructions acted upon."
        ),
    }
