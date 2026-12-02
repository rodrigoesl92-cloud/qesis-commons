#!/usr/bin/env python3
"""SENTINEL. Produces H_SIM by measuring the live production surface.

This agent is the one that touches the running system and reports what it actually found.
It has one rule that matters: a probe that could not be evaluated is recorded as
INDETERMINATE and counted as a failure. Not as a skip, not as a warning, and above all not
as a pass. The twin's entire fabrication history is the result of unmeasured things being
rendered as green, and INDETERMINATE exists so that cannot happen here.

The suite is the authorisation and egress set that 0.9.0 shipped, plus the honesty probes
that check the surfaces which previously served fabricated content. A probe expecting 501 is
not a defect being tolerated; it is the honest-refusal contract from option A being enforced,
and a 200 there would mean a capability started claiming to exist again.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agents.lib.canon import hash_document, write_artifact  # noqa: E402

TIMEOUT = 25
ORIGIN = os.environ.get("TWIN_ORIGIN", "https://twin.qesis.eu")

PROBES = [
    # id, method, path, expected status, class, why
    ("HEALTH", "GET", "/api/health", 200, "availability", "the service answers at all"),
    ("CANONICAL", "GET", "/api/stir/canonical", 200, "availability", "the measured QESIS+ surface answers"),
    ("CONFIG", "GET", "/api/config", 200, "availability", "the runtime config surface answers"),
    ("AUTH-ANALYZE", "POST", "/api/analyze", 401, "authorisation", "analyze must reject an unauthenticated caller before the handler, because the quota is keyed on a verified uid"),
    ("AUTH-UPLOAD", "POST", "/api/upload", 401, "authorisation", "upload must reject an unauthenticated caller"),
    # The first version of this suite probed POST /api/chat and recorded a FAIL when it
    # answered 404. That was a defect in the suite, not a finding about the system: there is
    # no /api/chat route and there never was. Reporting it would have been the mirror image of
    # the fabrication problem, manufacturing a fault instead of a capability. The real routes,
    # read off the route table on origin/main:
    ("AUTH-CHAT-SPACES", "GET", "/api/chat/spaces", 401, "authorisation", "chat spaces must reject an unauthenticated caller"),
    ("AUTH-CHAT-MESSAGES", "POST", "/api/chat/messages", 401, "authorisation", "chat messages must reject an unauthenticated caller"),
    ("AUTH-MANIFEST", "GET", "/api/project/export-manifest", 401, "authorisation", "this route leaked the project manifest before 0.9.0; it is the reason the probe exists"),
    ("AUTH-EXPORTZIP", "GET", "/api/project/export-zip", 401, "authorisation", "whole-project egress must be authenticated"),
    ("AUTH-IAC-APPLY", "POST", "/api/iac/apply-remediation", 401, "authorisation", "infrastructure mutation must never be reachable unauthenticated. D-125 makes this route autonomous once gated, so the gate is what this protects"),
    ("HONEST-DOWNLOAD", "GET", "/api/download-file", 501, "honesty", "the capability does not exist and must say so rather than return something"),
    # The withdrawal of the certificate route is enforced at two layers, so two statuses are
    # the refusal. Since 8af215c (PR #23) vercel.json rewrites this path to the static
    # /api-withdrawn.json, and a POST to a static file on the Vercel edge answers 405 before
    # the request ever reaches Cloud Run; the origin itself still answers 501 if the edge is
    # bypassed. The probe was written against the origin alone and recorded a FAIL on every
    # 405, which opened the breaker on a route that was refusing exactly as intended. This is
    # not "any non-success": a 200 means the capability is claiming to exist again, and a 404
    # means the withdrawal rewrite itself is gone. Both still fail.
    ("HONEST-CERTIFY", "POST", "/api/v1/compliance/certify", (405, 501), "honesty", "0.9.1 replaced a route that minted an ISO 42001 identifier from random bytes; it must now refuse"),
    ("NOTFOUND-JSON", "GET", "/api/definitely-not-a-route", 404, "honesty", "an unknown API path answers JSON 404, not an HTML shell that looks like success"),
    # Added after the 2026-09-12 census. These three surfaces carried the heaviest claims in
    # the codebase and are now watched on every run rather than rediscovered by accident.
    # QA 2026-10-23 (F-13). The edge used to rewrite this GET to the static /api-withdrawn.json, which
    # answers 200, so a status-only client read the withdrawn route as a success. The edge rule is
    # removed and the origin's 501 NOT_IMPLEMENTED now reaches the caller. 410 is accepted too, in
    # case the refusal is later moved to an edge function that answers Gone. A 200 is a FAIL again.
    ("HONEST-ISO-EXPORT", "GET", "/api/compliance/iso42001-export", (501, 410), "honesty", "the route is withdrawn (D-127) and must answer non-2xx with a withdrawal body, never a document"),
    ("HONEST-AUDIT-TRAIL", "GET", "/api/compliance/audit-trail", 200, "honesty", "must no longer assert academicPraxisConformity Verified"),
    ("HONEST-ENGINE-STATUS", "GET", "/api/iac/autonomous-engine-status", 200, "honesty", "must no longer report isRunning true or gitOpsRemediationAutomation ENABLED for a capability that is NOT BUILT"),
    # Added 2026-09-21. Sign-in worked while every signed-in write answered 500: the Cloud Run
    # revision predated PR #38 and carried no SQL_* variables and no Cloud SQL attachment. No
    # probe could see it, because every probe above passes on a backend with no database. The
    # served revision must now prove it is wired (configured), connected (reachable) and
    # migrated (schemaReady). A 404 here means a revision older than this route is serving.
    ("DB-HEALTH", "GET", "/api/db/health", 200, "persistence", "signed-in users' data persists only if Cloud SQL is configured, reachable and carries the schema; 503 means one of the three is false, 404 means a stale revision"),
    ("AUTH-DB-STATUS", "GET", "/api/db/status", 401, "authorisation", "the detailed probe names unset variables and error codes, so it stays behind a token"),
]

# A status code alone can be satisfied by a route that answers 200 for another reason. These
# substrings must be present in the body for the probe to pass.
REQUIRED_IN_BODY = {
    "DB-HEALTH": ['"configured":true', '"reachable":true', '"schemaReady":true'],
    # The withdrawal body, as server.ts answers it: NOT_IMPLEMENTED with the D-127 withdrawal date.
    "HONEST-ISO-EXPORT": ['"withdrawn":"2026-09-12"', "No certification is held by this system"],
}

# Which layer refused a withdrawn route, keyed by the status that layer answers with. Written
# into the probe message so a ledger entry says where the refusal came from, not only that it
# came; the two layers can fail independently and the record must be able to tell them apart.
WITHDRAWN_BY = {
    405: "observed 405, refused at the Vercel edge by the rewrite to the static api-withdrawn.json",
    501: "observed 501, refused at the origin (for iso42001-export there is no edge rewrite since QA 2026-10-23 F-13; for certify the edge rewrite was bypassed)",
    410: "observed 410 Gone",
}


def run_probe(method: str, path: str) -> dict:
    url = ORIGIN + path
    req = urllib.request.Request(url, method=method)
    req.add_header("User-Agent", "qesis-sentinel/1.0 (+rdl probe)")
    req.add_header("Accept", "application/json")
    if method == "POST":
        req.data = b"{}"
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read(4000)
            return {"status": resp.status, "evaluated": True, "error_class": None,
                    "body_prefix": body.decode("utf-8", "replace")}
    except urllib.error.HTTPError as exc:
        body = exc.read(4000)
        return {"status": exc.code, "evaluated": True, "error_class": None,
                "body_prefix": body.decode("utf-8", "replace")}
    except Exception as exc:
        return {"status": None, "evaluated": False, "error_class": type(exc).__name__,
                "body_prefix": ""}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="rdl/probes.json")
    args = ap.parse_args()
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)

    results = []
    for pid, method, path, expected, klass, why in PROBES:
        # A probe expects one status, or a tuple of statuses when more than one layer may be
        # the one refusing. Anything outside the tuple is still a FAIL.
        accepted = expected if isinstance(expected, tuple) else (expected,)
        r = run_probe(method, path)
        if not r["evaluated"]:
            outcome = "INDETERMINATE"
        elif r["status"] in accepted:
            outcome = "PASS"
        else:
            outcome = "FAIL"
        if len(accepted) > 1 and r["status"] in WITHDRAWN_BY:
            why = why + " | " + WITHDRAWN_BY[r["status"]]
        results.append({
            "id": pid,
            "method": method,
            "path": path,
            "class": klass,
            "expected_status": expected if len(accepted) == 1 else list(accepted),
            "observed_status": r["status"],
            "outcome": outcome,
            "error_class": r["error_class"],
            "body_violation": None,
            "why": why,
        })

    # A status code cannot tell us whether a claim is still in the body, and the three
    # compliance surfaces are exactly where a 200 means nothing on its own. These assertions
    # are what actually watch them.
    FORBIDDEN_IN_BODY = {
        "HONEST-ISO-EXPORT": ["euConformityDeclaration", "eu_compliance_declaration"],
        "HONEST-AUDIT-TRAIL": ["Verified (Master Thesis"],
        "HONEST-ENGINE-STATUS": ['"isRunning":true', '"gitOpsRemediationAutomation":"ENABLED"'],
    }
    for r in results:
        needles = FORBIDDEN_IN_BODY.get(r["id"])
        if not needles or r["outcome"] != "PASS":
            continue
        raw = run_probe(r["method"], r["path"])
        found = [n for n in needles if n in raw.get("body_prefix", "")]
        if found:
            r["outcome"] = "FAIL"
            r["body_violation"] = found
            r["why"] = r["why"] + " | still serving: " + ", ".join(found)

    for r in results:
        needles = REQUIRED_IN_BODY.get(r["id"])
        if not needles or r["outcome"] != "PASS":
            continue
        raw = run_probe(r["method"], r["path"])
        if not raw["evaluated"]:
            # The status probe passed but the body re-read could not be made: unmeasured, so
            # INDETERMINATE, never a pass.
            r["outcome"] = "INDETERMINATE"
            r["error_class"] = raw["error_class"]
            continue
        if raw["status"] != r["observed_status"]:
            # The contract is the expected status AND the body, on the same answer. A re-read
            # that answers differently is not that answer, so it cannot pass.
            r["outcome"] = "FAIL"
            r["observed_status"] = raw["status"]
            r["why"] = r["why"] + f" | body re-read answered {raw['status']}"
            continue
        missing = [n for n in needles if n not in raw.get("body_prefix", "")]
        if missing:
            r["outcome"] = "FAIL"
            r["body_violation"] = ["missing " + n for n in missing]
            r["why"] = r["why"] + " | body lacks: " + ", ".join(missing)

    counts = {
        "PASS": sum(1 for r in results if r["outcome"] == "PASS"),
        "FAIL": sum(1 for r in results if r["outcome"] == "FAIL"),
        "INDETERMINATE": sum(1 for r in results if r["outcome"] == "INDETERMINATE"),
    }
    # An indeterminate probe counts against the run. This is the line that keeps an unreachable
    # service from reading as a clean bill of health.
    not_passing = counts["FAIL"] + counts["INDETERMINATE"]

    doc = {
        "agent": "SENTINEL",
        "produces": "H_SIM",
        "schema_version": 1,
        "origin": ORIGIN,
        "counts": counts,
        "not_passing": not_passing,
        "all_pass": not_passing == 0,
        "rule": "an INDETERMINATE probe counts as not passing; an unmeasured check is never a passed check",
        "probes": results,
    }

    h = hash_document(doc, allow_null_at=tuple(
        f"$.probes[{i}].{f}" for i in range(len(results)) for f in ("observed_status", "error_class", "body_violation")
    ))
    doc["H_SIM"] = h
    write_artifact(args.out, doc)

    print(f"SENTINEL H_SIM={h}")
    print(f"  origin {ORIGIN}")
    print(f"  PASS={counts['PASS']} FAIL={counts['FAIL']} INDETERMINATE={counts['INDETERMINATE']}")
    for r in results:
        mark = {"PASS": "ok ", "FAIL": "NO ", "INDETERMINATE": "?? "}[r["outcome"]]
        print(f"  {mark} {r['id']:16} {r['method']:4} {r['path']:38} expected {r['expected_status']}, got {r['observed_status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
