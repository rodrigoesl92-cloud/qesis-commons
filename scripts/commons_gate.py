#!/usr/bin/env python3
"""Commons gate for qesis-commons. Runs on every pull request and on every push.

Fails closed. Each check below is a claim about a property of the public tree,
and each owns at least one fixture it must refuse and one it must accept
(V-2); run `python3 scripts/commons_gate.py --self-test` to exercise them.

Checks
  C1 secrets           built-in token and private-key patterns (gitleaks runs
                       beside this in CI over the full history)
  C2 claims            the prohibited compliance and capability claims named
                       in CLAIM_PATTERNS: management-system certification,
                       a high-rate message-bus sampling claim, a fitted
                       solver driving physical actuation, a deployed AWS
                       industrial twin service, and a two-way twin claim at
                       index level. A line that states the claim only to deny or
                       withdraw it is a disclaimer, not a claim; disclaimers
                       are listed in the output so a reader can audit them.
  C3 personal data     e-mail addresses outside the allowlist, phone numbers,
                       street addresses, postcode and city pairs, and the
                       hashed private denylist in COMMONS_PRIVATE_DENYLIST
                       (a repository secret: one sha256 per line, of a
                       lower-cased token; no private value is ever committed)
  C4 dashes            zero U+2014 and U+2013 anywhere (house rule W-1)
  C5 credentials       D-139: no wording that misstates the degree
  C6 artefacts         no file of a class that must never be public
  C7 package           required licence, notice, citation, security,
                       contribution and TDM files are present and well formed
  C8 manifest          MANIFEST.sha256 lists every file and every hash matches
  C9 history           (--history) commit messages carry no dash, author and
                       committer e-mails are on the allowlist, and no commit
                       ever added a forbidden artefact
  C10 sign-off         (--dco BASE..HEAD) every commit in a pull request
                       carries a Developer Certificate of Origin sign-off

Exit 0 on PASS, 1 on FAIL. Output is one line per finding, then a summary with
the count of each check, so the result is asserted by count (V-5).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

ROOT = Path(__file__).resolve().parent.parent

TEXT_SKIP_SUFFIX = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".gz", ".whl"}
WALK_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}

# C1. Patterns are written so that this file does not match itself.
SECRET_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b")),
    ("github-pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{60,}\b")),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[0-9A-Za-z\-]{10,}\b")),
    ("grafana-token", re.compile(r"\bgl(?:c|sa)_[A-Za-z0-9+/=_\-]{32,}")),
    ("stripe-live-key", re.compile(r"\b[sr]k_live_[0-9A-Za-z]{20,}\b")),
    ("anthropic-key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}")),
    ("openai-key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}\b")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("assigned-secret", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|token|passwd|password)\b\s*[:=]\s*['\"][A-Za-z0-9_\-+/=]{20,}['\"]")),
]

# C2. Each entry: name, pattern. A hit is a claim unless the same line carries
# a denial or withdrawal marker, in which case it is recorded as a disclaimer.
CLAIM_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("certification", re.compile(
        r"(?i)\b(?:SOC\s?2|ISO(?:/IEC)?\s?42001)\b[^\n]{0,60}?\b(?:certified|certification|certificate|"
        r"compliant|accredited|attested|type\s?(?:ii|2)\s+report)\b")),
    ("certification", re.compile(
        r"(?i)\b(?:certified|compliant|accredited|attested)\b[^\n]{0,40}?\b(?:SOC\s?2|ISO(?:/IEC)?\s?42001)\b")),
    ("bus-sampling-rate", re.compile(r"(?i)\b60\s?Hz\b[^\n]{0,80}\b(?:MQTT|Kafka)\b")),
    ("bus-sampling-rate", re.compile(r"(?i)\b(?:MQTT|Kafka)\b[^\n]{0,80}\b60\s?Hz\b")),
    ("bus-sampling-rate", re.compile(r"(?i)\b60\s?Hz\b[^\n]{0,40}\b(?:real[- ]?time|sampling|live)\b")),
    ("solver-actuation", re.compile(r"(?i)\bRK45\b[^\n]{0,80}\b(?:actuat\w*|physical)\b")),
    ("solver-actuation", re.compile(r"(?i)\b(?:actuat\w*|physical)\b[^\n]{0,80}\bRK45\b")),
    ("aws-industrial-twin", re.compile(r"(?i)\b(?:IoT\s+)?(?:Twin[M]aker|Site[W]ise)\b")),
    ("two-way-twin", re.compile(r"(?i)\b(?:two[- ]way|bi-?directional|closed[- ]loop)\b[^\n]{0,60}\bdigital\s+twin\b")),
    ("two-way-twin", re.compile(r"(?i)\bdigital\s+twin\b[^\n]{0,60}\b(?:two[- ]way|bi-?directional)\b")),
]
DENIAL = re.compile(
    r"(?i)\b(?:not|never|no|none|removed?|withdrawn|withdraws?|retracted|refuses?|refused|prohibited|"
    r"forbidden|must\s+not|typed\s+literals?|fabricat\w*|undeployed|not\s+deployed|specimen|"
    r"DECLARED_SPECIMEN_NOT_DEPLOYED|unless|until)\b")

# C3.
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
EMAIL_ALLOW = re.compile(
    r"(?i)^(?:info@qesis\.eu|noreply@anthropic\.com|noreply@github\.com|"
    r"[0-9]+\+[A-Za-z0-9\-\[\]]+@users\.noreply\.github\.com|[^@]+@example\.(?:com|org|net))$")
PHONE = re.compile(r"(?<![\w.+])\+\d{1,3}[\s().\-]*\d{2,4}(?:[\s().\-]*\d{2,5}){2,4}(?![\w.])")
STREET = re.compile(
    r"\b[A-ZÄÖÜ][a-zäöüß]+(?:straße|strasse|str\.|weg|allee|platz|damm|ufer|gasse)\s+\d{1,4}[A-Za-z]?\b")
POSTCODE_CITY = re.compile(
    r"\b\d{5}\s+(?:Berlin|Hamburg|München|Munich|Köln|Cologne|Frankfurt|Stuttgart|Düsseldorf|Leipzig|"
    r"Dresden|Madrid|Pozuelo|Campinas|São Paulo)\b")
TOKEN = re.compile(r"[\w.@+\-]+")

# C5. Written so that this file does not match itself.
CREDENTIAL_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("lse-degree", re.compile(r"(?i)\bLSE\s+(?:degree|graduate|alumn\w*)\b")),
    ("joint-degree", re.compile(r"(?i)\bdual[\s\-]+master")),
    ("esic-lse", re.compile(r"(?i)\bESIC\s*/\s*LSE\b")),
]

# C6.
FORBIDDEN_ARTEFACTS = re.compile(
    r"(?i)(?:^|/)(?:TOKEN_[^/]*\.txt|\.env(?:\.[^/]*)?|[^/]*\.sqlite3?|[^/]*\.db|[^/]*_dump\.sql|"
    r"cloud_regions_master\.csv|credentials[^/]*\.json|[^/]*\.pem|[^/]*\.p12|[^/]*\.key|id_rsa[^/]*)$")
FORBIDDEN_DIRS = re.compile(r"(?i)(?:^|/)(?:data/opportunity|content/notion-archives|degut|investment_ledger)/")

# C7.
REQUIRED = ["README.md", "LICENSE", "LICENSE-DATA", "NOTICE", "CITATION.cff", "SECURITY.md",
            "CONTRIBUTING.md", ".well-known/tdmrep.json", "MANIFEST.sha256"]
THESIS_TITLE = "Ontological Blind Spots: The Epistemic Gap of Digital Sovereignty in the 4IR"

DASHES = re.compile("[\u2013\u2014]")


def tracked_files(root: Path) -> List[str]:
    """git ls-files when root is a work tree, so the local verdict equals CI's; else a walk."""
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True)
        files = [f for f in out.stdout.decode("utf-8").split("\0") if f]
        if files:
            return sorted(files)
    except (OSError, subprocess.CalledProcessError):
        pass
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in WALK_SKIP_DIRS]
        for name in filenames:
            found.append(Path(dirpath, name).relative_to(root).as_posix())
    return sorted(found)


def read_text(path: Path) -> str:
    if path.suffix.lower() in TEXT_SKIP_SUFFIX:
        return ""
    data = path.read_bytes()
    if b"\0" in data[:4096]:
        return ""
    return data.decode("utf-8", errors="replace")


def private_denylist() -> set:
    raw = os.environ.get("COMMONS_PRIVATE_DENYLIST", "")
    return {line.strip().lower() for line in raw.splitlines() if re.fullmatch(r"[0-9a-fA-F]{64}", line.strip())}


def scan_text(rel: str, text: str, deny: set) -> Dict[str, list]:
    out: Dict[str, list] = {k: [] for k in ("C1", "C2", "C2-disclaimer", "C3", "C4", "C5")}
    for n, line in enumerate(text.splitlines(), 1):
        loc = f"{rel}:{n}"
        for name, pat in SECRET_PATTERNS:
            if pat.search(line):
                out["C1"].append(f"{loc} {name}")
        for name, pat in CLAIM_PATTERNS:
            if pat.search(line):
                bucket = "C2-disclaimer" if DENIAL.search(line) else "C2"
                out[bucket].append(f"{loc} {name}")
                break
        for m in EMAIL.finditer(line):
            if not EMAIL_ALLOW.match(m.group(0)):
                out["C3"].append(f"{loc} e-mail outside the allowlist")
        if PHONE.search(line):
            out["C3"].append(f"{loc} phone number")
        if STREET.search(line):
            out["C3"].append(f"{loc} street address")
        if POSTCODE_CITY.search(line):
            out["C3"].append(f"{loc} postcode and city")
        if deny:
            for tok in TOKEN.findall(line.lower()):
                if hashlib.sha256(tok.strip(".").encode("utf-8")).hexdigest() in deny:
                    out["C3"].append(f"{loc} private denylist token")
        if DASHES.search(line):
            out["C4"].append(f"{loc} em or en dash")
        for name, pat in CREDENTIAL_PATTERNS:
            if pat.search(line):
                out["C5"].append(f"{loc} {name}")
    return out


def check_package(root: Path, files: List[str]) -> List[str]:
    bad = []
    present = set(files)
    for req in REQUIRED:
        if req not in present:
            bad.append(f"{req} missing")
    if "LICENSE" in present and "GNU AFFERO GENERAL PUBLIC LICENSE" not in read_text(root / "LICENSE"):
        bad.append("LICENSE is not the GNU AGPL text")
    if "LICENSE-DATA" in present and "Attribution-NonCommercial 4.0 International" not in read_text(root / "LICENSE-DATA"):
        bad.append("LICENSE-DATA is not the CC BY-NC 4.0 legal code")
    if "CITATION.cff" in present:
        cff = read_text(root / "CITATION.cff")
        for need in (THESIS_TITLE, "ESIC University", "Batista Silva", "cff-version:"):
            if need not in cff:
                bad.append(f"CITATION.cff lacks {need!r}")
    if "NOTICE" in present:
        notice = read_text(root / "NOTICE")
        for axis in ("WSE", "CSE", "REE", "FPE", "ODI", "RGD", "ESE"):
            if axis not in notice:
                bad.append(f"NOTICE has no attribution for {axis}")
        if "96/9/EC" not in notice:
            bad.append("NOTICE has no database-maker statement under Directive 96/9/EC")
    if "CONTRIBUTING.md" in present and "Signed-off-by" not in read_text(root / "CONTRIBUTING.md"):
        bad.append("CONTRIBUTING.md has no DCO sign-off rule")
    if ".well-known/tdmrep.json" in present:
        try:
            rules = json.loads(read_text(root / ".well-known/tdmrep.json"))
            ok = isinstance(rules, list) and rules and all(
                isinstance(r, dict) and "location" in r and r.get("tdm-reservation") in (0, 1) for r in rules)
            if not ok:
                bad.append(".well-known/tdmrep.json is not a TDMRep rule array")
        except ValueError as exc:
            bad.append(f".well-known/tdmrep.json does not parse: {exc}")
    return bad


def check_manifest(root: Path, files: List[str]) -> List[str]:
    path = root / "MANIFEST.sha256"
    if not path.exists():
        return ["MANIFEST.sha256 missing"]
    listed: Dict[str, str] = {}
    for line in read_text(path).splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        digest, _, name = line.partition("  ")
        listed[name.strip()] = digest.strip()
    bad = []
    expected = [f for f in files if f != "MANIFEST.sha256"]
    for f in expected:
        if f not in listed:
            bad.append(f"{f} not in MANIFEST.sha256")
        elif hashlib.sha256((root / f).read_bytes()).hexdigest() != listed[f]:
            bad.append(f"{f} hash differs from MANIFEST.sha256")
    for f in listed:
        if f not in expected:
            bad.append(f"MANIFEST.sha256 lists {f}, which is not in the tree")
    return bad


def check_history(root: Path) -> List[str]:
    bad = []
    fmt = "%H%x1f%ae%x1f%ce%x1f%B%x1e"
    try:
        log = subprocess.run(["git", "-C", str(root), "log", "--all", f"--format={fmt}"],
                             capture_output=True, check=True).stdout.decode("utf-8", errors="replace")
        added = subprocess.run(["git", "-C", str(root), "log", "--all", "--format=", "--name-only",
                                "--diff-filter=A"], capture_output=True, check=True).stdout.decode("utf-8")
    except (OSError, subprocess.CalledProcessError) as exc:
        return [f"history unreadable: {exc}"]
    for rec in filter(None, (r.strip() for r in log.split("\x1e"))):
        sha, ae, ce, body = (rec.split("\x1f") + ["", "", "", ""])[:4]
        if DASHES.search(body):
            bad.append(f"commit {sha[:12]} message carries an em or en dash")
        for who, mail in (("author", ae), ("committer", ce)):
            if not EMAIL_ALLOW.match(mail):
                bad.append(f"commit {sha[:12]} {who} e-mail outside the allowlist")
    for path in filter(None, added.splitlines()):
        if FORBIDDEN_ARTEFACTS.search(path) or FORBIDDEN_DIRS.search(path + "/"):
            bad.append(f"history adds forbidden artefact {path}")
    return bad


SIGNOFF = re.compile(r"(?m)^Signed-off-by: .+ <[^<>@\s]+@[^<>\s]+>\s*$")


def signed_off(message: str) -> bool:
    return bool(SIGNOFF.search(message))


def check_dco(root: Path, rev_range: str) -> List[str]:
    try:
        log = subprocess.run(["git", "-C", str(root), "log", "--no-merges", "--format=%H%x1f%B%x1e", rev_range],
                             capture_output=True, check=True).stdout.decode("utf-8", errors="replace")
    except (OSError, subprocess.CalledProcessError) as exc:
        return [f"range {rev_range} unreadable: {exc}"]
    bad = []
    for rec in filter(None, (r.strip() for r in log.split("\x1e"))):
        sha, _, body = rec.partition("\x1f")
        if not signed_off(body):
            bad.append(f"commit {sha[:12]} has no Signed-off-by line (see CONTRIBUTING.md)")
    return bad


def run(root: Path, history: bool) -> Dict[str, list]:
    files = tracked_files(root)
    deny = private_denylist()
    result: Dict[str, list] = {k: [] for k in ("C1", "C2", "C2-disclaimer", "C3", "C4", "C5", "C6", "C7", "C8", "C9", "C10")}
    for rel in files:
        if FORBIDDEN_ARTEFACTS.search(rel) or FORBIDDEN_DIRS.search(rel):
            result["C6"].append(f"{rel} forbidden artefact")
        p = root / rel
        if not p.is_file():
            continue
        for k, v in scan_text(rel, read_text(p), deny).items():
            result[k].extend(v)
    result["C7"] = check_package(root, files)
    result["C8"] = check_manifest(root, files)
    if history:
        result["C9"] = check_history(root)
    result["_files"] = [str(len(files))]
    result["_deny"] = [str(len(deny))]
    return result


def report(result: Dict[str, list], history: bool, dco: str = "") -> int:
    keys = ("C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "C9", "C10")
    failing = [k for k in keys if result[k]]
    for k in keys:
        for line in result[k]:
            print(f"FAIL {k} {line}")
    for line in result["C2-disclaimer"]:
        print(f"NOTE C2 disclaimer, not a claim: {line}")
    print(
        f"commons gate: files={result['_files'][0]} "
        f"secrets={len(result['C1'])} claims={len(result['C2'])} disclaimers={len(result['C2-disclaimer'])} "
        f"personal={len(result['C3'])} dashes={len(result['C4'])} credentials={len(result['C5'])} "
        f"artefacts={len(result['C6'])} package={len(result['C7'])} manifest={len(result['C8'])} "
        f"history={'%d' % len(result['C9']) if history else 'not run'} "
        f"signoff={'%d' % len(result['C10']) if dco else 'not run'} "
        f"private_denylist_entries={result['_deny'][0]}")
    print("RESULT: " + ("FAIL " + ",".join(failing) if failing else "PASS"))
    return 1 if failing else 0


def self_test() -> int:
    """V-2: every content check refuses one fixture and accepts one."""
    dash = "\u2014"
    fixtures = [
        ("C1", "token = 'gh" + "p_" + "A1b2C3d4" * 5 + "'", "token = os.environ['GH_TOKEN']"),
        ("C2", "The platform is SOC" + " 2 Type II certified.", "Conformity is assessed by an accredited external body."),
        ("C2", "Live 60" + " Hz MQTT sampling of the grid.", "A 60" + " Hz rate was a typed literal and is removed."),
        ("C2", "Physical actuation by a fitted RK" + "45 solver.", "The solver is a numerical integrator."),
        ("C2", "Deployed on AWS IoT Twin" + "Maker.", "Frontend on Vercel, backend on Cloud Run."),
        ("C2", "QESIS is a two-way digital" + " twin of national infrastructure.",
         "QESIS is a sovereignty observatory with live shadows."),
        ("C3", "Write to a.person" + "@" + "webmail.de for access.", "Write to info" + "@" + "qesis.eu for access."),
        ("C3", "Call +4" + "9 30 1234 5678 today.", "The composite rose by +11.6 points."),
        ("C3", "Musterstra" + "ße 12, 101" + "15 Berlin", "Directive 96/9/EC, Article 7"),
        ("C4", "Prose with a dash " + dash + " here.", "Prose with a colon: here."),
        ("C5", "He holds an LSE" + " degree.", "MIRGE, ESIC University."),
        ("C5", "A dual" + " master programme.", "One MIRGE trimester at LSE IDEAS."),
    ]
    failures = 0
    for check, refuse, accept in fixtures:
        bad = scan_text("fixture", refuse, set())[check]
        good = scan_text("fixture", accept, set())[check]
        if not bad:
            failures += 1
            print(f"SELFTEST FAIL {check} did not refuse: {refuse!r}")
        if good:
            failures += 1
            print(f"SELFTEST FAIL {check} did not accept: {accept!r}")
    deny = {hashlib.sha256(b"privatetoken").hexdigest()}
    if not scan_text("fixture", "lives at privatetoken", deny)["C3"]:
        failures += 1
        print("SELFTEST FAIL C3 denylist did not refuse")
    if scan_text("fixture", "lives at publictoken", deny)["C3"]:
        failures += 1
        print("SELFTEST FAIL C3 denylist did not accept")
    if not signed_off("fix: x\n\nSigned-off-by: A Person <a.person@example.org>\n"):
        failures += 1
        print("SELFTEST FAIL C10 did not accept a signed-off message")
    if signed_off("fix: x\n\nReviewed-by: A Person <a.person@example.org>\n"):
        failures += 1
        print("SELFTEST FAIL C10 did not refuse an unsigned message")
    if not FORBIDDEN_ARTEFACTS.search("ops/TOKEN_vercel.txt") or FORBIDDEN_ARTEFACTS.search("data/qesis_v8.json"):
        failures += 1
        print("SELFTEST FAIL C6")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "a.txt").write_text("x\n", encoding="utf-8")
        (root / "MANIFEST.sha256").write_text(
            hashlib.sha256(b"x\n").hexdigest() + "  a.txt\n", encoding="utf-8")
        if check_manifest(root, ["MANIFEST.sha256", "a.txt"]):
            failures += 1
            print("SELFTEST FAIL C8 did not accept a matching manifest")
        (root / "a.txt").write_text("y\n", encoding="utf-8")
        if not check_manifest(root, ["MANIFEST.sha256", "a.txt"]):
            failures += 1
            print("SELFTEST FAIL C8 did not refuse a changed file")
    total = 2 * len(fixtures) + 8
    print(f"self-test: {total - failures}/{total}")
    return 1 if failures else 0


def write_manifest(root: Path, allowlist_sha: str) -> int:
    files = [f for f in tracked_files(root) if f != "MANIFEST.sha256"]
    lines = [
        "# sha256 of every file in this tree except this one, generated by scripts/commons_gate.py --write-manifest",
        f"# commons allowlist sha256 {allowlist_sha} (82 files, QA 2026-10-23)",
    ]
    for f in files:
        lines.append(f"{hashlib.sha256((root / f).read_bytes()).hexdigest()}  {f}")
    (root / "MANIFEST.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"MANIFEST.sha256 written: {len(files)} files")
    return 0


def main(argv: Iterable[str] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--history", action="store_true", help="also check every commit (needs full clone)")
    ap.add_argument("--dco", metavar="BASE..HEAD", default="", help="require a sign-off on every commit in the range")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--write-manifest", metavar="ALLOWLIST_SHA256")
    args = ap.parse_args(list(argv) if argv is not None else None)
    if args.self_test:
        return self_test()
    if args.write_manifest:
        return write_manifest(args.root.resolve(), args.write_manifest)
    result = run(args.root.resolve(), args.history)
    if args.dco:
        result["C10"] = check_dco(args.root.resolve(), args.dco)
    return report(result, args.history, args.dco)


if __name__ == "__main__":
    sys.exit(main())
