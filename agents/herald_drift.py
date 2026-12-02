#!/usr/bin/env python3
"""HERALD. Produces H_DRF, the hash of the drift report.

Drift is the difference between infra/declared_state.json, which is version controlled and
changes only by deliberate commit, and what SCOUT observed. The asymmetry is the point: a
declared state derived from the running system would define whatever the system is doing as
correct and could never detect anything.

Severity is assigned by rule, not by judgement:

  CRITICAL  an authorisation invariant does not hold, a prohibited claim is being served, or
            a declared DNS record has stopped resolving.
            These are the failure classes the twin has actually committed before.
  HIGH      a required endpoint is unreachable, the served version is below the floor, or
            something references a hostname that does not exist.
  MEDIUM    an endpoint answers a status other than the one declared, or a declared DNS
            record could not be queried by its type and so is unmeasured rather than dark.
  INFO      something worth recording that is not a fault, including capabilities the
            declared state already says are NOT BUILT. A known gap is not drift; an
            undeclared gap is.

A drift report with zero findings is a result. A drift report that could not be produced is
not a clean run, and the agent exits non-zero so nothing downstream can read the absence of
findings as an absence of problems.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agents.lib.canon import hash_document, write_artifact  # noqa: E402

TIMEOUT = 20
SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "INFO": 3}


def probe(origin: str, route: str, method: str) -> dict:
    url = origin + route
    req = urllib.request.Request(url, method=method)
    req.add_header("User-Agent", "qesis-herald/1.0 (+drift)")
    req.add_header("Accept", "application/json")
    if method == "POST":
        req.data = b"{}"
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return {"status": resp.status, "reachable": True, "body_prefix": resp.read(240).decode("utf-8", "replace")}
    except urllib.error.HTTPError as exc:
        return {"status": exc.code, "reachable": True, "body_prefix": exc.read(240).decode("utf-8", "replace")}
    except Exception as exc:
        return {"status": 0, "reachable": False, "body_prefix": f"<{type(exc).__name__}>"}


def version_tuple(v: str | None) -> tuple[int, ...] | None:
    if not v:
        return None
    parts = v.strip().lstrip("v").split(".")
    try:
        return tuple(int(p) for p in parts[:3])
    except ValueError:
        return None


def dns_record_present(host: str, rtype: str) -> bool | None:
    """True if a record of the declared type is served at host, False if not, None if unmeasured.

    Type-aware on purpose. The first version of this check ran socket.getaddrinfo() against
    every declared name, and getaddrinfo only asks for A and AAAA. _dmarc.qesis.eu is TXT-only,
    so the moment 2c37024 declared the CAA and TXT records the herald raised a CRITICAL
    DRIFT-DNS-DARK for a record that `nslookup -type=TXT _dmarc.qesis.eu` answered correctly,
    and the breaker opened on a false positive. A and AAAA keep the address lookup exactly as
    before; every other type is queried as that type.
    """
    if rtype in ("A", "AAAA"):
        try:
            socket.getaddrinfo(host, 443)
            return True
        except Exception:
            return False
    return _nslookup_has_answer(host, rtype)


def _nslookup_has_answer(host: str, rtype: str) -> bool | None:
    """Query one record type with nslookup, stdlib only, and read whether an answer came back.

    dnspython is not a dependency of this repository and the workflow installs only jsonschema,
    so the query is a subprocess. An answer line starts with the queried name and carries an
    "=" (text =, rdata_257 =, canonical name =, mail exchanger =, nameserver =). Lines that
    start with "*" are resolver errors (NXDOMAIN, No answer), and the referral section is cut
    off, so the zone's own SOA or NS lines cannot pass as an answer for a name that has none.
    None means the type could not be queried at all, for example a resolver client that does
    not know the type; that is recorded as unmeasured, never as dark and never as present.
    """
    try:
        run = subprocess.run(
            ["nslookup", f"-type={rtype}", host],
            capture_output=True, text=True, timeout=TIMEOUT, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = run.stdout + "\n" + run.stderr
    if "unknown query type" in out.lower():
        return None
    needle = host.lower().rstrip(".")
    for line in out.splitlines():
        low = line.strip().lower()
        if low.startswith("authoritative answers can be found"):
            break
        if low.startswith(needle) and "=" in low:
            return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--declared", default="infra/declared_state.json")
    ap.add_argument("--asset-state", default="rdl/asset_state.json")
    ap.add_argument("--out", default="rdl/drift.json")
    args = ap.parse_args()
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)

    with open(args.declared, encoding="utf-8") as fh:
        declared = json.load(fh)
    with open(args.asset_state, encoding="utf-8") as fh:
        observed = json.load(fh)

    origin = observed.get("origin") or declared["services"]["frontend"]["origin"]
    findings: list[dict] = []

    # 1. Declared endpoints against what SCOUT saw.
    for route, spec in declared["endpoints"].items():
        seen = observed.get("endpoints", {}).get(route)
        if seen is None:
            findings.append(
                {
                    "id": f"DRIFT-ENDPOINT-MISSING:{route}",
                    "severity": "HIGH",
                    "declared": spec,
                    "observed": {"status": "NOT_OBSERVED"},
                    "detail": "declared endpoint was not observed by SCOUT at all",
                }
            )
            continue
        if spec.get("must_be_reachable") and not seen.get("reachable"):
            findings.append(
                {
                    "id": f"DRIFT-UNREACHABLE:{route}",
                    "severity": "HIGH",
                    "declared": spec,
                    "observed": {"reachable": False, "status": seen.get("status", "NOT_OBSERVED")},
                    "detail": "a required endpoint did not answer",
                }
            )
        elif seen.get("status") != spec.get("expected_status"):
            findings.append(
                {
                    "id": f"DRIFT-STATUS:{route}",
                    "severity": "MEDIUM",
                    "declared": spec,
                    "observed": {"status": seen.get("status", "NOT_OBSERVED")},
                    "detail": "endpoint answered a status other than the declared one",
                }
            )

    # 2. Version floor.
    served = None
    for e in observed.get("endpoints", {}).values():
        if e.get("server_version"):
            served = e["server_version"]
            break
    floor = version_tuple(declared.get("version_floor"))
    got = version_tuple(served)
    if floor and got and got < floor:
        findings.append(
            {
                "id": "DRIFT-VERSION-BELOW-FLOOR",
                "severity": "HIGH",
                "declared": {"version_floor": declared["version_floor"]},
                "observed": {"served_version": served},
                "detail": "production is serving a build older than the declared floor",
            }
        )
    elif floor and got is None:
        findings.append(
            {
                "id": "DRIFT-VERSION-UNKNOWN",
                "severity": "MEDIUM",
                "declared": {"version_floor": declared["version_floor"]},
                "observed": {"served_version": "NOT_REPORTED"},
                "detail": "no endpoint reported a version, so the floor could not be checked. An unchecked floor is not a met floor",
            }
        )

    # 3. Authorisation invariants. These are measured live, because an invariant that is only
    #    asserted in a document has never once stopped anything.
    for inv in declared["authorisation_invariants"]:
        result = probe(origin, inv["route"], inv["method"])
        holds = result["status"] == inv["expected_status"]
        if not holds:
            findings.append(
                {
                    "id": f"DRIFT-AUTH:{inv['id']}",
                    "severity": "CRITICAL",
                    "declared": {"route": inv["route"], "expected_status": inv["expected_status"], "why": inv["why"]},
                    "observed": {"status": result["status"], "reachable": result["reachable"]},
                    "detail": "an authorisation invariant does not hold in production",
                }
            )

    # 4. Prohibited claims on the surfaces whose bodies SCOUT captured.
    for route in declared["endpoints"]:
        result = probe(origin, route, "GET")
        body = result.get("body_prefix", "").lower()
        for claim in declared["prohibited_claims"]:
            if claim.lower() in body:
                findings.append(
                    {
                        "id": f"DRIFT-CLAIM:{route}:{claim}",
                        "severity": "CRITICAL",
                        "declared": {"prohibited": claim},
                        "observed": {"route": route},
                        "detail": "a prohibited conformity or immutability claim appeared in a served response",
                    }
                )

    # 5. DNS. Added 2026-09-12 after qesis.eu was found alive and www.qesis.eu dead, the exact
    #    inverse of what the project's own records said. A domain is infrastructure, it drifts
    #    like anything else, and nobody was watching it. The declared zone lives in
    #    infra/dns_declared_state.json and is compared against live resolution here.
    #
    #    Severity reasoning: a declared record that stops resolving is CRITICAL, because the
    #    domain going dark is the failure mode that takes everything with it. A hostname that
    #    something references but which does not exist is HIGH, because that is what happened to
    #    the acceptance gate: it was aimed at a host with no record and its failures stopped
    #    meaning anything.
    dns_path = os.path.join(os.path.dirname(args.declared), "dns_declared_state.json")
    if os.path.exists(dns_path):
        with open(dns_path, encoding="utf-8") as fh:
            dns_declared = json.load(fh)

        #    Each record is checked by a query of ITS declared type. Checking a TXT-only name
        #    such as _dmarc.qesis.eu by address lookup reports it dark when it is not, which is
        #    the false CRITICAL that opened the breaker after 2c37024. Presence is all that is
        #    checked here: the declared _dmarc value is a truncated transcription and must not
        #    be compared byte for byte. One query per name and type; the apex declares three
        #    CAA records and that is one question, not three.
        checked: set[tuple[str, str]] = set()
        for rec in dns_declared.get("records", []):
            host = rec.get("name")
            rtype = (rec.get("type") or "A").upper()
            if (host, rtype) in checked:
                continue
            checked.add((host, rtype))
            present = dns_record_present(host, rtype)
            declared_rec = {"type": rec.get("type"), "data": rec.get("data"), "ttl": rec.get("ttl")}
            if present is None:
                findings.append({
                    "id": f"DRIFT-DNS-UNMEASURED:{host}",
                    "severity": "MEDIUM",
                    "declared": declared_rec,
                    "observed": {"resolves": "NOT_MEASURED"},
                    "detail": f"the declared {rtype} record could not be queried by type on this host, so its presence is unknown. An unmeasured record is neither resolved nor dark",
                })
            elif not present:
                findings.append({
                    "id": f"DRIFT-DNS-DARK:{host}",
                    "severity": "CRITICAL",
                    "declared": declared_rec,
                    "observed": {"resolves": False},
                    "detail": "a declared DNS record no longer resolves. The domain going dark takes every surface with it",
                })

        for gap in dns_declared.get("absent_and_referenced", []):
            host = gap.get("name")
            try:
                socket.getaddrinfo(host, 443)
                now_exists = True
            except Exception:
                now_exists = False
            if now_exists:
                findings.append({
                    "id": f"DNS-RESOLVED:{host}",
                    "severity": "INFO",
                    "declared": {"status": "NO RECORD EXISTS"},
                    "observed": {"resolves": True},
                    "detail": "a hostname the declared state records as absent now resolves. Not a fault, but the declared state is stale and should be updated",
                })
            else:
                findings.append({
                    "id": f"DRIFT-DNS-REFERENCED-BUT-ABSENT:{host}",
                    "severity": "HIGH",
                    "declared": {"status": "NO RECORD EXISTS", "referenced_by": gap.get("referenced_by", "unknown")},
                    "observed": {"resolves": False},
                    "detail": "something in this project points at a hostname that does not exist. This is how an acceptance gate ends up failing against a healthy production",
                })

    # 6. Known gaps are recorded as INFO so the report is complete without inflating severity.
    for gap in declared["capabilities_not_built"]:
        findings.append(
            {
                "id": f"KNOWN-GAP:{gap}",
                "severity": "INFO",
                "declared": {"status": "NOT_BUILT"},
                "observed": {"status": "NOT_BUILT"},
                "detail": "declared as not built, and still not built. This is an accurate record, not a fault",
            }
        )

    findings.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["id"]))
    counts = {s: sum(1 for f in findings if f["severity"] == s) for s in SEVERITY_ORDER}

    doc = {
        "agent": "HERALD",
        "produces": "H_DRF",
        "schema_version": 1,
        "origin": origin,
        "declared_from": args.declared,
        "observed_from": {"commit": observed.get("repository", {}).get("commit"), "H_AST": observed.get("H_AST")},
        "counts": counts,
        "actionable_count": counts["CRITICAL"] + counts["HIGH"] + counts["MEDIUM"],
        "findings": findings,
    }

    h = hash_document(doc)
    doc["H_DRF"] = h
    write_artifact(args.out, doc)

    print(f"HERALD H_DRF={h}")
    print(f"  CRITICAL={counts['CRITICAL']} HIGH={counts['HIGH']} MEDIUM={counts['MEDIUM']} INFO={counts['INFO']}")
    for f in findings:
        if f["severity"] != "INFO":
            print(f"  {f['severity']:8} {f['id']}  {f['detail']}")
    if counts["CRITICAL"]:
        print("HERALD: critical drift. The policy agent decides, this agent only reports.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
