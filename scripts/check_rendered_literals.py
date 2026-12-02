#!/usr/bin/env python3
"""Rendered-literal gate. Data integrity doctrine, 2026-09-21 (ops/DATA_INTEGRITY_INVENTORY.md).

Every number, percentage, score, count and status word the twin renders must be one of two things:
MEASURED (computed at render time from a real source: the live index through src/lib/qesisModel.ts,
an endpoint, the granted OAuth scopes, a probe) or UNMEASURED (rendered through <Unmeasured cause=.../>).
A plausible literal typed into JSX is neither. This gate fails when one appears.

What it flags, in src/components/*.tsx, src/App.tsx and src/data/*.ts (and Math.random in server.ts):
  JSX    a JSX text node carrying a metric: a decimal, a percentage, a ratio "n / m", a number with a unit
         (ms, Hz, msgs/s, TWh, GB ...), or a status word (CONNECTED, ACTIVE, PASS, VERIFIED, HEALTHY ...)
  PROP   a metric-named property set to a numeric literal (score, valueScore, latencyMs, confidence,
         uptime, synergy, complianceScore, vulnerabilityScore, capacityTbps ...)
  STATUS a status property set to a success word ('healthy', 'CONNECTED_ACTIVE', 'VERIFIED', 'passed' ...)
  FALLBACK  a rendered fallback to a typed figure: {x || '57.2'}, {x ?? 12}
  RANDOM Math.random() used for anything but an identifier (.toString(36), an id or suffix)

Allowlist: scripts/rendered_literal_allowlist.json, entries {file, match, justification}. A finding is
allowed when its file matches and its text contains `match`. Every entry needs a justification of at
least 20 characters saying why the literal is not a measurement (a legal citation, a version of a
standard, a fixed product price, a model parameter already labelled SIMULATED on the same panel).

Usage: python scripts/check_rendered_literals.py [--list]   (--list prints every finding, allowed or not)
Exit 1 on any finding not in the allowlist; the message names file:line and the fix.
"""
from __future__ import annotations

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOWLIST = os.path.join(ROOT, "scripts", "rendered_literal_allowlist.json")  # not under policy/: OPA loads every JSON there as data, and a root array fails the COUNSEL gate

# Case-insensitive for words that are claims in any capitalisation (Copilot, #49: "10 Strategic Choke Points
# Verified" is as much a typed status as "VERIFIED"); badge words that are ordinary English in lower case
# (ACTIVE, PASS, LIVE, SUCCESS ...) count when written as a badge, in capitals.
STATUS_WORDS = re.compile(
    r"\b(connected|passed|healthy|verified|compliant|operational|online|synced|synchronized|certified|attested|"
    r"validated|sealed|cleared)\b|\b(ACTIVE|PASS|LIVE|SUCCESS|NOMINAL|ENFORCED|SECURED)\b",
    re.I,
)
_BADGE_ONLY = {"ACTIVE", "PASS", "LIVE", "SUCCESS", "NOMINAL", "ENFORCED", "SECURED"}
# A status word that is negated in the same phrase ("not verified", "unverified" is a different word,
# "no standard is attested", "Not certified") is the honest form and is not flagged.
NEGATED = re.compile(r"\b(not|no|never|none|nothing|without|isn't|is not|n't)\b[^.;:|]{0,40}$", re.I)
METRIC = (
    r"(\d+(?:\.\d+)?\s*%"                      # 96%
    r"|\b\d+\.\d+\b"                            # 57.2
    r"|\b\d+\s*/\s*\d+\b"                       # 4 / 35, 94/100
    r"|\b\d[\d,]*\s*(?:ms|MB|GB|TB|Hz|msgs/s|req/s|TWh|GW|MW|Tbps|kbps)\b)"
)
PROP_NAMES = (
    "score|valueScore|healthScore|overallScore|complianceScore|vulnerabilityScore|sovereigntyScore|riskScore|"
    "securityScore|synergy|latency|latencyMs|uptime|throughput|confidence|accuracy|percent|pct|capacityTbps|"
    "rtoHours|qps|val|value|exposure"
)
PROP = re.compile(r"\b(" + PROP_NAMES + r")\s*:\s*-?\d+(?:\.\d+)?\b")
STATUS = re.compile(  # case-insensitive, see STATUS_WORDS
    r"\bstatus\s*:\s*['\"](healthy|active|connected|passed|verified|compliant|online|synchronized|success|"
    r"CONNECTED_ACTIVE)['\"](?!\s*\|)",
    re.I,
)  # a type union ('healthy' | 'warning') is a declaration, not a value
FALLBACK = re.compile(r"(\|\||\?\?)\s*(['\"`]-?\d+(?:[.,]\d+)?\s*%?['\"`]|-?\d+(?:\.\d+)?)\s*\}")
RANDOM = re.compile(r"Math\.random\(\)")
RANDOM_OK = re.compile(r"Math\.random\(\)\s*\.toString\(36\)|Math\.round\(Math\.random\(\)\s*\*\s*1e9\)|id\b|Id\b|runId|uniqueSuffix|generationId|MsgId|AUDIT-")

FIX = (
    "fix: render the value from its source (the useQesisIndex()/qesisModel selectors, an endpoint, the granted scopes, "
    "a probe) or render <Unmeasured cause=\"...\"/>; if it is not a measurement at all (a citation, a standard's version, "
    "a price, a SIMULATED model parameter labelled on the same panel) add {file, match, justification} to "
    "scripts/rendered_literal_allowlist.json"
)


def strip_comments(s: str) -> str:
    s = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), s, flags=re.S)
    s = re.sub(r"\{/\*.*?\*/\}", lambda m: re.sub(r"[^\n]", " ", m.group(0)), s, flags=re.S)
    return re.sub(r"(?m)(^|[^:'\"`])//[^\n]*", lambda m: m.group(1) + " " * (len(m.group(0)) - len(m.group(1))), s)


def line_of(s: str, pos: int) -> int:
    return s.count("\n", 0, pos) + 1


def scan_file(rel: str) -> list[tuple[int, str, str]]:
    raw = open(os.path.join(ROOT, rel), encoding="utf-8").read()
    s = strip_comments(raw)
    hits: list[tuple[int, str, str]] = []
    is_tsx = rel.endswith(".tsx")
    if is_tsx:
        for m in re.finditer(r">([^<>{}]+)<", s):
            t = m.group(1)
            if ";" in t or "=" in t or "const " in t or "=>" in t or "&&" in t:
                continue
            tt = " ".join(t.split())
            if not tt:
                continue
            status_hit = any(
                not NEGATED.search(tt[: w.start()]) and (w.group(2) is None or w.group(2) in _BADGE_ONLY and w.group(2).isupper())
                for w in STATUS_WORDS.finditer(tt)
            )
            if re.search(METRIC, tt) or status_hit:
                hits.append((line_of(s, m.start(1)), "JSX", tt[:140]))
        for m in FALLBACK.finditer(s):
            lit = m.group(2).strip("'\"` %")
            # `|| 0` after a count is the count of nothing, not a typed figure; skip literal zero.
            if re.fullmatch(r"-?0+(\.0+)?", lit):
                continue
            ctx = s[max(0, m.start() - 60): m.start()]
            if re.search(r"(width|height|size|delay|duration|timeout|zIndex|opacity)\s*[:=][^,;]*$", ctx):
                continue
            hits.append((line_of(s, m.start()), "FALLBACK", s[max(0, m.start() - 40): m.end()].strip().replace("\n", " ")[:140]))
    for m in PROP.finditer(s):
        hits.append((line_of(s, m.start()), "PROP", m.group(0)))
    for m in STATUS.finditer(s):
        hits.append((line_of(s, m.start()), "STATUS", m.group(0)))
    lines = raw.splitlines()
    for m in RANDOM.finditer(s):
        ln = line_of(s, m.start())
        text = lines[ln - 1].strip() if ln - 1 < len(lines) else ""
        if not RANDOM_OK.search(text):
            hits.append((ln, "RANDOM", text[:140]))
    return hits


def targets() -> list[str]:
    out = []
    for d in ("src/components", "src", "src/data"):
        for f in sorted(os.listdir(os.path.join(ROOT, d))):
            if f.endswith((".tsx", ".ts")) and not f.endswith(".d.ts"):
                out.append(f"{d}/{f}")
    return out


def main() -> int:
    list_all = "--list" in sys.argv
    allow = json.load(open(ALLOWLIST, encoding="utf-8")) if os.path.exists(ALLOWLIST) else []
    bad_entries = [e for e in allow if len(str(e.get("justification", "")).strip()) < 20 or not e.get("file") or not e.get("match")]
    if bad_entries:
        for e in bad_entries:
            print(f"::error::allowlist entry without file, match or a 20-character justification: {json.dumps(e)}")
        return 1
    used = set()
    findings = []
    files = targets()
    for rel in files:
        for ln, rule, text in scan_file(rel):
            ok = None
            for i, e in enumerate(allow):
                if e["file"] == rel and e["match"] in text:
                    ok = i
                    break
            if ok is not None:
                used.add(ok)
            findings.append((rel, ln, rule, text, ok))
    # server.ts: random numbers only (the model mesh parameters are labelled SIMULATED at the route level).
    for ln, rule, text in scan_file("server.ts"):
        if rule == "RANDOM":
            ok = next((i for i, e in enumerate(allow) if e["file"] == "server.ts" and e["match"] in text), None)
            if ok is not None:
                used.add(ok)
            findings.append(("server.ts", ln, rule, text, ok))

    new = [f for f in findings if f[4] is None]
    if list_all:
        for rel, ln, rule, text, ok in findings:
            print(f"{'allowed' if ok is not None else 'NEW    '} {rel}:{ln}: [{rule}] {text}")
    for i, e in enumerate(allow):
        if i not in used:
            print(f"warning: allowlist entry matches nothing (remove it): {e['file']} :: {e['match']}")
    print(f"rendered-literal gate: {len(findings)} literal(s) found, {len(findings) - len(new)} allowlisted with a justification, {len(new)} new")
    if new:
        for rel, ln, rule, text, _ in new:
            print(f"::error file={rel},line={ln}::[{rule}] {text}")
            print(f"  {rel}:{ln}: [{rule}] {text}\n    {FIX}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
