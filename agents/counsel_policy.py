#!/usr/bin/env python3
"""COUNSEL. Produces H_POL by evaluating policy/qesis.rego with a real OPA binary.

The distinction this file exists to enforce: a policy that is written down is a document; a
policy that is evaluated is a gate. Only the second one has ever stopped anything.

Failure behaviour is the whole design. If the OPA binary is absent, if evaluation errors, if
the verdict is malformed, or if any required input is missing, this agent records FAIL and
exits non-zero. It never records "no violations found" for a policy it did not manage to
run. That is D-120 and D-125 section 3.1 in code: a missing or erroring policy engine is a
FAIL, never a pass.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agents.lib.canon import hash_document, write_artifact  # noqa: E402


def fail(doc_path: str, reason: str, detail: str = "") -> int:
    doc = {
        "agent": "COUNSEL",
        "produces": "H_POL",
        "schema_version": 1,
        "evaluated": False,
        "verdict": {
            "allow": False,
            "breaker": "OPEN",
            "escalate": True,
            "violations": [reason],
            "action_violations": [],
            "policy_package": "qesis.gate",
        },
        "failure_reason": reason,
        "failure_detail": detail or "none",
    }
    h = hash_document(doc)
    doc["H_POL"] = h
    write_artifact(doc_path, doc)
    print(f"COUNSEL FAIL: {reason}", file=sys.stderr)
    if detail:
        print(detail, file=sys.stderr)
    print(f"COUNSEL H_POL={h} (verdict DENY, breaker OPEN)")
    print("An unrun policy is not a passed policy. D-120, and D-125 section 3.1.")
    return 3


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy-dir", default="policy")
    ap.add_argument("--declared", default="infra/declared_state.json")
    ap.add_argument("--asset-state", default="rdl/asset_state.json")
    ap.add_argument("--telemetry", default="rdl/telemetry.json")
    ap.add_argument("--drift", default="rdl/drift.json")
    ap.add_argument("--action", default="", help="optional proposed-mutation document to authorise")
    ap.add_argument("--out", default="rdl/policy.json")
    args = ap.parse_args()
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)

    opa = shutil.which("opa")
    if not opa:
        return fail(args.out, "the OPA binary is not on PATH, so the gate was not evaluated")

    try:
        with open(args.declared, encoding="utf-8") as fh:
            declared = json.load(fh)
        with open(args.asset_state, encoding="utf-8") as fh:
            asset = json.load(fh)
        with open(args.telemetry, encoding="utf-8") as fh:
            telemetry = json.load(fh)
        with open(args.drift, encoding="utf-8") as fh:
            drift = json.load(fh)
    except Exception as exc:
        return fail(args.out, "a required input document could not be read", f"{type(exc).__name__}: {exc}")

    # No proposed action in a scheduled observation run. The neutral document below satisfies
    # every action rule honestly: an empty action against an owned target, zero blast radius,
    # a recorded rollback path of "none required", no spend, no pivot. It is not a bypass;
    # every condition is positively established, which is exactly what the policy demands.
    if args.action:
        with open(args.action, encoding="utf-8") as fh:
            action = json.load(fh)
    else:
        action = {
            "kind": "observe",
            "target": "github.com/rodrigoesl92-cloud/STIR-QESIS-Digital-Twin",
            "blast_radius": 0,
            "blast_radius_limit": 25,
            "rollback_path": "no mutation proposed; nothing to roll back",
            "increases_spend": False,
            "architectural_pivot": False,
        }

    payload = {
        "declared": declared,
        "telemetry": telemetry,
        "drift": drift,
        "action": action,
        "hashes": {
            "H_AST": asset.get("H_AST"),
            "H_TLM": telemetry.get("H_TLM"),
            "H_DRF": drift.get("H_DRF"),
        },
    }

    input_path = os.path.join(os.path.dirname(args.out) or ".", "_policy_input.json")
    with open(input_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)

    try:
        proc = subprocess.run(
            [opa, "eval", "--format", "json", "--data", args.policy_dir,
             "--input", input_path, "data.qesis.gate.verdict"],
            capture_output=True, text=True, timeout=120,
        )
    except Exception as exc:
        return fail(args.out, "OPA evaluation could not be started", f"{type(exc).__name__}: {exc}")

    if proc.returncode != 0:
        return fail(args.out, "OPA evaluation returned an error", proc.stderr.strip()[:2000])

    try:
        raw = json.loads(proc.stdout)
        verdict = raw["result"][0]["expressions"][0]["value"]
    except Exception as exc:
        return fail(args.out, "the OPA verdict could not be parsed", f"{type(exc).__name__}: {exc}")

    for key in ("allow", "breaker", "escalate", "violations", "action_violations"):
        if key not in verdict:
            return fail(args.out, f"the OPA verdict is missing the field {key}")

    doc = {
        "agent": "COUNSEL",
        "produces": "H_POL",
        "schema_version": 1,
        "evaluated": True,
        "opa_version": subprocess.run([opa, "version"], capture_output=True, text=True).stdout.split("\n")[0].strip(),
        "policy_dir": args.policy_dir,
        "verdict": {
            "allow": bool(verdict["allow"]),
            "breaker": str(verdict["breaker"]),
            "escalate": bool(verdict["escalate"]),
            "violations": sorted(verdict["violations"]),
            "action_violations": sorted(verdict["action_violations"]),
            "policy_package": verdict.get("policy_package", "qesis.gate"),
        },
        "failure_reason": "none",
        "failure_detail": "none",
    }

    h = hash_document(doc)
    doc["H_POL"] = h
    write_artifact(args.out, doc)

    v = doc["verdict"]
    print(f"COUNSEL H_POL={h}")
    print(f"  evaluated by {doc['opa_version']}")
    print(f"  allow={v['allow']} breaker={v['breaker']} escalate={v['escalate']}")
    for msg in v["violations"]:
        print(f"  VIOLATION      {msg}")
    for msg in v["action_violations"]:
        print(f"  ACTION DENIED  {msg}")
    if not v["violations"] and not v["action_violations"]:
        print("  no violations. The policy ran and found nothing, which is different from not running")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
