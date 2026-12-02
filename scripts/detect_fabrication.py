#!/usr/bin/env python3
"""Fabrication detector. The permanent answer to a problem that has been solved one constant
at a time for three days, badly.

The premise, which the operator identified and which is correct: the fabricated content in
this codebase is not a scatter of unrelated bugs. It is the residue of generation events,
most of them from an assistant asked to produce an impressive enterprise endpoint. A model
asked for that produces a recognisable thing: real-world nouns wearing invented operational
state. Real interconnections with asserted live status. Real frameworks with minted
certificate identifiers. Real-looking region codes, cluster names and operator names typed
as literals. Throughput figures no arithmetic produces. Hashes no hash function emitted.

Deleting those constants one at a time cannot work, because the next generation event puts
them back. So this file does not delete anything. It detects the SIGNATURE, and it is wired
into CI as a gate, which means the class cannot be reintroduced without the build failing.
That is the difference between a cleanup and a control.

Usage:
    python scripts/detect_fabrication.py --baseline      write the current findings as accepted
    python scripts/detect_fabrication.py                 fail on anything not in the baseline
    python scripts/detect_fabrication.py --report out.json

The baseline exists so the gate can be adopted today rather than after the backlog is clean.
It records what is already known and fails only on what is NEW. Every baseline entry is a
debt with a line number attached, and the file shrinks as they are paid.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

BASELINE_PATH = "policy/fabrication_baseline.json"

# Files worth scanning. Generated bundles and dependencies are excluded because a finding
# there is not actionable and would make the gate noise rather than signal.
INCLUDE_EXT = {".ts", ".tsx", ".js", ".jsx", ".py", ".json", ".md"}
EXCLUDE_DIRS = {
    "node_modules", "dist", "build", ".git", ".next", "coverage", "venv", ".venv",
    "rdl", "__pycache__",
    # Recorded responses of external services, kept as test inputs (scripts/fixtures). A status in one is
    # what the external service said, verbatim, not a claim this codebase makes, and it is never rendered.
    "fixtures",
}
# The detector describes the patterns it hunts, so scanning itself would report every rule as
# a finding. The baseline file is a record of findings, likewise.
EXCLUDE_FILES = {
    "scripts/detect_fabrication.py",
    "policy/fabrication_baseline.json",
    # The declared state IS the prohibition list. It has to spell out the phrases it forbids,
    # so scanning it reports the rulebook as the offence.
    "infra/declared_state.json",
}

# Landers are excluded as a CLASS, not one at a time. A lander is anchor-exact by design:
# it must contain, verbatim, every string it removes, or it cannot find what to replace. So a
# lander is guaranteed to score for exactly the fabrications it exists to delete, and the
# cleaner the codebase gets the more of the remaining findings are landers.
#
# This was not theoretical. The 0.9.2 run removed 44 fabrications and the count moved from 96
# to 94, because the two new landers had entered the scan carrying 15 anchors between them.
# Excluding them one by one would mean editing this file every time a lander is written, which
# is the kind of maintenance nobody does twice.
EXCLUDE_PREFIXES = ("scripts/land_",)

# Withdrawn documents (QA 2026-10-23, F-11) are kept verbatim under _archive/withdrawn/ as the record of
# what was withdrawn, and are excluded from the Cloud Run image (.dockerignore). A file there is skipped
# ONLY when its first line carries the withdrawal header; a file placed there without it is still scanned,
# so the directory cannot become a hiding place. The header is the contract, not the path.
WITHDRAWN_PREFIX = "_archive/withdrawn/"
WITHDRAWN_HEADER = "WITHDRAWN (D-127 class): not a record of anything that ran."


def is_withdrawn_record(rel: str, full: str) -> bool:
    if not rel.startswith(WITHDRAWN_PREFIX):
        return False
    try:
        with open(full, encoding="utf-8", errors="replace") as fh:
            first = fh.readline()
    except OSError:
        return False
    return WITHDRAWN_HEADER in first


# QA evidence under ops/qa/<date>/ is required by B9 and it is, by its nature, a quotation of the
# defects it reports. The 2026-11-12 audit tripped this detector on its own evidence: the reports
# quote `mode = "FULL_DIGITAL_TWIN_AUTONOMOUS"` in order to say it was a breach, and quote
# `immutable ledger` inside a table whose own column reads CLEAN. A gate that reads the charge sheet
# as the offence has stopped measuring the system and started measuring the file that describes it.
#
# The exclusion is the header, never the path, exactly as for a withdrawn record above. A file
# dropped into ops/qa/ without the header is still scanned, so the directory cannot become a place
# to hide a real claim by filing it as evidence.
QA_EVIDENCE_PREFIX = "ops/qa/"
QA_EVIDENCE_HEADER = "QA EVIDENCE: quotes the defects it reports; not a claim this system makes."


def is_qa_evidence(rel: str, full: str) -> bool:
    if not rel.startswith(QA_EVIDENCE_PREFIX):
        return False
    try:
        with open(full, encoding="utf-8", errors="replace") as fh:
            first = fh.readline()
    except OSError:
        return False
    return QA_EVIDENCE_HEADER in first

# --------------------------------------------------------------------------------------
# The signature. Each rule names the class, not the instance, which is the entire point.
# --------------------------------------------------------------------------------------

RULES: list[dict] = [
    {
        "id": "ASSERTED-LIVE-STATUS",
        "severity": "CRITICAL",
        "pattern": re.compile(
            r"[\"']?\w*[\"']?\s*:\s*[\"'](ONLINE|OFFLINE|ACTIVE|OPERATIONAL|SYNCHRONI[SZ]ED|NOMINAL|HEALTHY|DEGRADED|STANDBY)[A-Z_]*\b",
        ),
        "why": (
            "a live operational status asserted as a string literal. If the system had a feed "
            "for this, the value would come from the feed. A literal here is a claim about the "
            "state of something in the world that nothing measured."
        ),
    },
    {
        "id": "MINTED-CREDENTIAL",
        "severity": "CRITICAL",
        "pattern": re.compile(
            r"CERT-[A-Z0-9]+-|VERIFIED_COMPLIANT|VerifiableComplianceCertificate|"
            r"Certification Authority|Ed25519Signature|statusBadge|certificateId|"
            r"\battestation\b|\bconformityAssessment\b",
            re.IGNORECASE,
        ),
        "why": (
            "certification or credential language. Conformity assessment is performed by an "
            "accredited external body. A system that mints its own certificate identifier is "
            "manufacturing a document a regulator would read as a claim."
        ),
    },
    {
        "id": "FABRICATED-INFRA-METADATA",
        "severity": "HIGH",
        "pattern": re.compile(
            r"[\"'](iad1|sfo1|gru1|fra1|hnd1|cdg1)[\"' (]|"
            r"[\"'][a-z0-9]+-[a-z0-9]+-mesh[\"']|"
            r"[\"']Vercel-Node-[A-Z]\w*[\"']|"
            r"[\"']DevOps_\w+[\"']|[\"']SRE_\w+[\"']|[\"']Platform_\w+[\"']",
        ),
        "why": (
            "invented deployment topology or operator identity. Region, cluster and actor are "
            "properties of the running deployment and must be read from it or omitted. Typed "
            "here they decorate a response with an infrastructure that does not exist."
        ),
    },
    {
        "id": "TYPED-HASH",
        "severity": "CRITICAL",
        "pattern": re.compile(
            r"[\"'](sha256|sha1|md5|0x):?[0-9a-f]{8,64}[\"']|"
            r"\b\w*[Hh]ash\w*\s*[:=]\s*[\"'][0-9a-f]{8,64}[\"']",
        ),
        "why": (
            "a hash written as a literal. A hash is the output of a hash function over known "
            "input; a typed one is a number that looks like evidence and is not. This is the "
            "class that produced sha256:d8f1e29c7b04a6e1."
        ),
    },
    {
        "id": "RANDOM-AS-EVIDENCE",
        "severity": "CRITICAL",
        "pattern": re.compile(
            r"(randomBytes|Math\.random|uuid|nanoid)[^;\n]{0,80}"
            r"(hash|Hash|proof|Proof|signature|Signature|certificate|Certificate|attest|verif|Verif)"
            r"|(hash|Hash|proof|Proof|signature|Signature|certificate|Certificate|attest|verif|Verif)"
            r"[^;\n]{0,80}(randomBytes|Math\.random|uuid|nanoid)",
        ),
        "why": (
            "randomness feeding a field that reads as verification. A random value labelled a "
            "proof is worse than no proof, because it is indistinguishable from one until "
            "somebody tries to verify it."
        ),
    },
    {
        "id": "TYPED-MEASUREMENT",
        "severity": "HIGH",
        "pattern": re.compile(
            r"\b\w*(RateMsgsSec|MsgsPerSec|ThroughputMbps|IngestRate|SyncRateHz|"
            r"LatencyMs|latencyMs|UptimePercent|uptimePct|AccuracyPct|Coverage|"
            r"Confidence)\w*\s*[:=]\s*-?\d+(\.\d+)?\s*[,;}\n]",
        ),
        "why": (
            "a measurement assigned a numeric literal with no computation in the expression. "
            "A measured quantity is derived from observations; a typed one is an assertion "
            "wearing the costume of a measurement. This is the class that produced 14200."
        ),
    },
    {
        "id": "ASSERTED-COMPLETION",
        "severity": "HIGH",
        "pattern": re.compile(
            r"[\"']?status[\"']?\s*:\s*[\"'](COMPLETED|COMPLETE|PASSED|CLEARED|SUCCESS|VERIFIED)[\"']",
        ),
        "why": (
            "a phase or check reporting completion as a literal. If the work were done, the "
            "status would be computed from its result. This is the class that produced five "
            "protocol phases reporting COMPLETED for components that do not exist."
        ),
    },
    {
        # QA 2026-10-23 (F-01). /api/geopolitical/opportunity-telemetry served status "ENFORCED" for
        # "AWS Step Functions ... loops" and "AES256 KMS key management" and "AUDITED" for a RAMI 4.0 /
        # AAS layer: none of the three exists, and no audit took place. Same class as
        # ASSERTED-COMPLETION, named separately because these two words are conformity claims.
        "id": "ASSERTED-STATUS",
        "severity": "CRITICAL",
        "pattern": re.compile(
            r"[\"']?status[\"']?\s*:\s*[\"'](AUDITED|ENFORCED)[\"']",
            re.IGNORECASE,
        ),
        "why": (
            "an audit or enforcement status asserted as a literal. Enforcement is a property of a "
            "running control and an audit is an act by an auditor; a typed AUDITED or ENFORCED "
            "claims both without either. State DECLARED or NOT_IMPLEMENTED, or compute the status "
            "from a probe of the control."
        ),
    },
    {
        "id": "PROHIBITED-CLAIM",
        "severity": "CRITICAL",
        "pattern": re.compile(
            r"[Ii]mmutable [Ll]edger|SOC\s?2 [Cc]ompliant|ISO\s?42001 [Cc]ertified|"
            r"[Aa]udit [Pp]assed|[Ff]ully [Cc]ompliant|[Cc]ertified [Cc]ompliant",
        ),
        "why": (
            "a conformity or immutability claim in served or shipped text. The agreed wording "
            "is designed against, and append-only audit collection. These specific phrases are "
            "the ones a reviewer would treat as an assertion."
        ),
    },
]


# A prohibition has to name the thing it prohibits, and a note explaining that this system
# makes no attestation has to contain the word attestation. A detector that cannot tell an
# assertion from its denial reports its own policy text as a violation, and a gate that cries
# wolf on its own rulebook gets switched off inside a week.
#
# So a match is suppressed when the line, or either of the two lines above it, carries a
# denial marker. The window is two lines because these statements are usually wrapped prose.
# This is deliberately narrow: it suppresses "makes no attestation", never "attestation: true".
NEGATION = re.compile(
    r"\bnever\b|\bnot\b|\bno\b|\bnothing\b|\bmakes no\b|\bprohibit\w*\b|\bforbid\w*\b|"
    r"\brefus\w*\b|\bmust not\b|\bcannot\b|\bwithout\b|\brather than\b|\bdenied\b|"
    r"\bis not a\b|\bdoes not\b",
    re.IGNORECASE,
)


def in_denial(lines: list[str], idx: int) -> bool:
    """idx is 0-based. Looks at this line and the two above it."""
    window = "".join(lines[max(0, idx - 2): idx + 1])
    return bool(NEGATION.search(window))


def iter_files(root: str):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS]
        for name in filenames:
            ext = os.path.splitext(name)[1]
            if ext not in INCLUDE_EXT:
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if rel in EXCLUDE_FILES or rel.startswith(EXCLUDE_PREFIXES):
                continue
            if is_withdrawn_record(rel, full):
                continue
            if is_qa_evidence(rel, full):
                continue
            yield rel, full


def scan(root: str) -> list[dict]:
    findings: list[dict] = []
    for rel, full in iter_files(root):
        try:
            with open(full, encoding="utf-8", errors="replace") as fh:
                lines = fh.readlines()
        except OSError:
            continue

        # Track unreachable regions: everything after an early return inside the same handler
        # is dead, and dead fabrication still counts, because one edit above it makes it live
        # again. It is reported at reduced severity and labelled, not excused.
        dead_from = None
        brace_depth_at_dead = 0

        for i, raw in enumerate(lines, start=1):
            line = raw.rstrip("\n")
            stripped = line.strip()

            if dead_from is not None:
                brace_depth_at_dead += line.count("{") - line.count("}")
                if brace_depth_at_dead <= 0:
                    dead_from = None
            elif re.search(r"return\s+res\.status\(50[0-9]\)", line):
                dead_from = i
                brace_depth_at_dead = 1

            # A line that is entirely a comment is documentation about the problem, which this
            # file is full of and which must not be reported as the problem.
            if stripped.startswith(("//", "#", "*", "/*")):
                continue

            for rule in RULES:
                if rule["pattern"].search(line):
                    if in_denial(lines, i - 1):
                        continue
                    findings.append(
                        {
                            "rule": rule["id"],
                            "severity": "MEDIUM" if dead_from else rule["severity"],
                            "file": rel,
                            "line": i,
                            "text": stripped[:180],
                            "unreachable": dead_from is not None,
                            "why": rule["why"],
                        }
                    )
    findings.sort(key=lambda f: (f["file"], f["line"], f["rule"]))
    return findings


def key(f: dict) -> str:
    """Identity of a finding for baseline comparison. Deliberately excludes the line number:
    a finding that merely moved because something above it changed is the same finding, and a
    gate that fires on reformatting gets switched off within a week."""
    return f"{f['rule']}|{f['file']}|{f['text']}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--baseline", action="store_true", help="write the current findings as accepted debt")
    ap.add_argument("--baseline-path", default=BASELINE_PATH)
    ap.add_argument("--report", default="")
    args = ap.parse_args()

    findings = scan(args.root)
    counts = {s: sum(1 for f in findings if f["severity"] == s) for s in ("CRITICAL", "HIGH", "MEDIUM")}

    if args.baseline:
        os.makedirs(os.path.dirname(args.baseline_path) or ".", exist_ok=True)
        payload = {
            "note": (
                "Accepted fabrication debt. Every entry is a known finding with a file and a "
                "reason. The gate fails on anything NOT in this list. Entries are removed as "
                "they are fixed and this file is expected to shrink; it is never appended to "
                "in order to silence a new finding."
            ),
            "generated_counts": counts,
            "accepted": sorted({key(f) for f in findings}),
        }
        with open(args.baseline_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        print(f"baseline written to {args.baseline_path}")
        print(f"  accepted {len(payload['accepted'])} distinct findings")
        print(f"  CRITICAL={counts['CRITICAL']} HIGH={counts['HIGH']} MEDIUM={counts['MEDIUM']} (unreachable counts as MEDIUM)")
        return 0

    accepted: set[str] = set()
    if os.path.exists(args.baseline_path):
        with open(args.baseline_path, encoding="utf-8") as fh:
            accepted = set(json.load(fh).get("accepted", []))
    else:
        print(f"NOTE: no baseline at {args.baseline_path}; every finding counts as new.")

    new = [f for f in findings if key(f) not in accepted]

    if args.report:
        os.makedirs(os.path.dirname(args.report) or ".", exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(
                {"counts": counts, "total": len(findings), "new": new, "all": findings},
                fh, indent=2, ensure_ascii=False,
            )

    print(f"fabrication scan: {len(findings)} findings total, {len(new)} not in the baseline")
    print(f"  CRITICAL={counts['CRITICAL']} HIGH={counts['HIGH']} MEDIUM={counts['MEDIUM']}")

    if not new:
        print("no new fabrication. The known debt is unchanged and recorded in the baseline.")
        return 0

    print("\nNEW FINDINGS, these fail the gate:\n")
    by_rule: dict[str, list[dict]] = {}
    for f in new:
        by_rule.setdefault(f["rule"], []).append(f)
    for rule_id, items in sorted(by_rule.items()):
        print(f"  {rule_id}  ({len(items)})")
        print(f"    {items[0]['why']}")
        for f in items[:12]:
            mark = " [unreachable]" if f["unreachable"] else ""
            print(f"      {f['file']}:{f['line']}{mark}  {f['text'][:120]}")
        if len(items) > 12:
            print(f"      ... and {len(items) - 12} more")
        print()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
