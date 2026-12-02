#!/usr/bin/env python3
"""ARCHITECT. Seals the run into an RDL record and decides the circuit breaker.

    RDL = SHA-256( H_AST || H_TLM || H_DRF || H_POL || H_SIM )

Concatenation of the five hex digests in that fixed order, hashed once. The order is part
of the definition; a different order is a different chain and the two must never be
compared.

The breaker is deterministic, which is the only kind worth having. It opens when any of
these hold, and nothing else is consulted:

  1. Any component hash is absent or malformed. A null is not a pass (D-120).
  2. The policy verdict denies, or the policy could not be evaluated (D-125 section 3.1).
  3. SENTINEL recorded any probe as FAIL or INDETERMINATE.
  4. HERALD recorded any CRITICAL drift finding.

Open means the run is not sealed as good and the Emergency Mobile Interrupt fires. It does
not mean anything was rolled back; nothing in this sequence mutates the system. Under D-125
section 6 the operator is reached exactly here and not for routine passes.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agents.lib.canon import sha256_hex, write_artifact  # noqa: E402

HEX64 = re.compile(r"^[0-9a-f]{64}$")
ORDER = ["H_AST", "H_TLM", "H_DRF", "H_POL", "H_SIM"]
SOURCES = {
    "H_AST": ("rdl/asset_state.json", "SCOUT"),
    "H_TLM": ("rdl/telemetry.json", "ANALYST"),
    "H_DRF": ("rdl/drift.json", "HERALD"),
    "H_POL": ("rdl/policy.json", "COUNSEL"),
    "H_SIM": ("rdl/probes.json", "SENTINEL"),
}


def load(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rdl-dir", default="rdl")
    ap.add_argument("--out", default="rdl/record.json")
    args = ap.parse_args()

    docs: dict[str, dict | None] = {}
    hashes: dict[str, str | None] = {}
    for name, (path, agent) in SOURCES.items():
        doc = load(path)
        docs[name] = doc
        value = doc.get(name) if isinstance(doc, dict) else None
        hashes[name] = value if isinstance(value, str) and HEX64.match(value) else None

    reasons: list[str] = []

    missing = [n for n in ORDER if hashes[n] is None]
    if missing:
        reasons.append(
            "component hashes absent or malformed: " + ", ".join(missing)
            + ". A null is not a pass (D-120)"
        )

    pol = docs["H_POL"] or {}
    verdict = pol.get("verdict") or {}
    if not pol.get("evaluated"):
        reasons.append("the policy gate was not evaluated; a missing or erroring policy engine is a FAIL, never a pass (D-125 section 3.1)")
    elif not verdict.get("allow"):
        vs = list(verdict.get("violations", [])) + list(verdict.get("action_violations", []))
        reasons.append("the policy gate denied: " + ("; ".join(vs) if vs else "no reason recorded"))

    sen = docs["H_SIM"] or {}
    sc = sen.get("counts") or {}
    if sc.get("FAIL") or sc.get("INDETERMINATE"):
        reasons.append(
            f"probe suite not clean: FAIL={sc.get('FAIL', '?')} INDETERMINATE={sc.get('INDETERMINATE', '?')}. "
            "An unmeasured probe counts against the run"
        )

    her = docs["H_DRF"] or {}
    hc = her.get("counts") or {}
    if hc.get("CRITICAL"):
        crit = [f["id"] for f in her.get("findings", []) if f.get("severity") == "CRITICAL"]
        reasons.append("critical drift: " + ", ".join(crit))

    breaker = "OPEN" if reasons else "CLOSED"

    if breaker == "CLOSED":
        rdl = sha256_hex("".join(hashes[n] for n in ORDER).encode("ascii"))  # type: ignore[arg-type]
    else:
        # No composite is minted for a run that did not pass. A sealed-looking hash on a bad
        # run is exactly the artefact that makes a fabricated record look defensible.
        rdl = None

    record = {
        "record_type": "RDL",
        "schema_version": 1,
        "definition": "SHA-256(H_AST || H_TLM || H_DRF || H_POL || H_SIM), hex digests concatenated in that order",
        "sealed_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run": {
            "workflow_run_id": os.environ.get("GITHUB_RUN_ID", "local"),
            "workflow_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", "local"),
            "commit": (docs["H_AST"] or {}).get("repository", {}).get("commit"),
            "ref": (docs["H_AST"] or {}).get("repository", {}).get("ref"),
        },
        "components": {
            n: {"hash": hashes[n], "agent": SOURCES[n][1], "artifact": SOURCES[n][0]} for n in ORDER
        },
        "rdl": rdl,
        "breaker": breaker,
        "breaker_reasons": reasons,
        "escalate": breaker == "OPEN",
        "conformity_note": (
            "This is an internal control record. It is not a conformity assessment and makes no "
            "attestation under ISO/IEC 42001 or SOC 2; those frameworks are what the control "
            "design is written against."
        ),
        "ledger_note": (
            "Appended to a git-backed append-only record until the Firestore audit collection "
            "arrives with M13 under D-124. The wording is append-only audit collection, never "
            "immutable ledger."
        ),
    }

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    write_artifact(args.out, record)

    print("ARCHITECT")
    for n in ORDER:
        print(f"  {n:6} {hashes[n] or 'ABSENT'}  ({SOURCES[n][1]})")
    print(f"  RDL    {rdl or 'NOT MINTED, the run did not pass'}")
    print(f"  BREAKER {breaker}")
    for r in reasons:
        print(f"    reason: {r}")

    if breaker == "OPEN":
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write("## RDL breaker OPEN\n\n")
                for r in reasons:
                    fh.write(f"- {r}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
