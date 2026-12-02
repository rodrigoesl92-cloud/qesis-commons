"""SENTINEL: the gate. Nothing enters the register or leaves toward the public without it."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .. import config, style
from ..compliance import validate_provenance, validate_ranges
from ..runtime import BaseQesisAgent
from ..store import utcnow

ASSET_REF = re.compile(r"QES-A\d{4}")
NUMBER = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:%|percent)?\b")


#: Directory names the doctrine audit does not descend into: dependency,
#: environment and cache trees hold text this repository neither wrote nor
#: may rewrite.
_DOCTRINE_PRUNE = frozenset({
    ".git", "node_modules", "__pycache__", ".venv", "venv", ".tox",
    ".mypy_cache", ".pytest_cache", "dist", "build", "site-packages",
})


def _doctrine_markdown(root: Path) -> List[Path]:
    """Markdown files under root, sorted, for the doctrine audit.

    Path.rglob raises OSError from inside its iterator, so a single unreadable
    directory would end the whole audit. This walk descends one directory at a
    time with an explicit stack, treats an unreadable directory or entry as
    empty, and never follows symbolic links.
    """
    found: List[Path] = []
    stack = [Path(root)]
    while stack:
        current = stack.pop()
        try:
            entries = list(current.iterdir())
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir():
                    if entry.name not in _DOCTRINE_PRUNE:
                        stack.append(entry)
                elif entry.suffix == ".md":
                    found.append(entry)
            except OSError:
                continue
    return sorted(found)


class Sentinel(BaseQesisAgent):
    NAME = "SENTINEL"
    MANDATE = (
        "Validate every intake before ingest and every claim before publication. "
        "PASS, REVIEW or BLOCK, with the exact defects named. No waivers."
    )
    OPERATIONS = (
        "validate_intake",
        "gate_publication",
        "verify_chain",
        "licence_audit",
        "pending_approvals",
        "doctrine_audit",
        "connector_review",
        "integrity_audit",
    )
    HIGH_RISK_OPERATIONS = ()

    # -- intake gate -------------------------------------------------------
    def op_validate_intake(
        self,
        intake_id: str = "",
        item: Optional[Dict[str, Any]] = None,
        values: Optional[Dict[str, Any]] = None,
        waiver_requested_by: str = "",
    ) -> Dict[str, Any]:
        """Provenance completeness, licence fitness, coverage gate, range anomalies."""
        if item is None and intake_id:
            row = self.store.query_one(
                f"SELECT * FROM {self.store.table('intake_packages')} WHERE intake_id = ?",
                (intake_id,),
            )
            if not row:
                item = {}
            else:
                item = {
                    "title": row["title"],
                    "origin_url": row["origin_url"],
                    "publisher": row["publisher"],
                    "license": row["license"],
                    "retrieved_at": row["retrieved_at"],
                    "sha256": row["sha256"],
                }
        item = item or {}

        prov = validate_provenance(item)
        range_problems = validate_ranges(values or {})
        defects = list(prov["defects"]) + [f"out_of_range:{p}" for p in range_problems]
        verdict = "BLOCK" if (prov["verdict"] == "BLOCK" or range_problems) else prov["verdict"]

        waiver = None
        if waiver_requested_by:
            waiver = {
                "requested_by": waiver_requested_by,
                "granted": False,
                "response": (
                    "Refused. The gate does not open once. The request is logged with "
                    "the identity of whoever asked, which is the point of logging it."
                ),
            }

        if intake_id:
            self.store.execute(
                f"UPDATE {self.store.table('intake_packages')} SET verdict = ?, defects = ? "
                f"WHERE intake_id = ?",
                (verdict, "; ".join(defects), intake_id),
            )

        return {
            "intake_id": intake_id or None,
            "verdict": verdict,
            "defects": defects,
            "range_problems": range_problems,
            "waiver": waiver,
            "unblock_condition": (
                "Supply the missing provenance fields and correct out-of-range values, "
                "then resubmit. Nothing enters the register incomplete."
                if verdict != "PASS"
                else None
            ),
            "big_gate": config.BIG_COVERAGE_GATE,
        }

    # -- publication gate --------------------------------------------------
    def op_gate_publication(
        self,
        text: str = "",
        register: str = "general",
        claimed_assets: Optional[List[str]] = None,
        carries_uncertainty: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Style doctrine, claim-to-asset trace, uncertainty survival."""
        style_report = style.scan(text, register=register)

        refs = set(ASSET_REF.findall(text or "")) | set(claimed_assets or [])
        numbers = NUMBER.findall(text or "")
        orphan = bool(numbers) and not refs

        has_vintage = bool(re.search(r"\bv8\.0\b|vintage", text or "", re.IGNORECASE))
        has_caveat = bool(
            re.search(
                r"\bcoverage\b|\bgap\b|\buncertain|\bsingle[- ]sourced\b|\bn\s*=\s*\d+",
                text or "",
                re.IGNORECASE,
            )
        )
        if carries_uncertainty is not None:
            has_caveat = has_caveat or carries_uncertainty

        blocks: List[str] = []
        if style_report["verdict"] == "BLOCK":
            blocks.append(
                "writing doctrine: " + ", ".join(
                    sorted({b["rule"] for b in style_report["blocking"]})
                )
            )
        if orphan:
            blocks.append("orphan claim: numbers present with no QES-A#### asset trace")
        if numbers and not has_caveat:
            blocks.append("uncertainty stripped: no coverage, n or gap note travels with the number")
        if numbers and not has_vintage:
            blocks.append("vintage missing: public numbers carry their vintage")

        verdict = "BLOCK" if blocks else ("REVIEW" if style_report["advisory"] else "PASS")
        return {
            "verdict": verdict,
            "blocking_reasons": blocks,
            "style": style_report,
            "asset_refs": sorted(refs),
            "numbers_found": len(numbers),
            "vintage_present": has_vintage,
            "uncertainty_present": has_caveat,
            "register": register,
        }

    # -- audit -------------------------------------------------------------
    def op_verify_chain(self) -> Dict[str, Any]:
        """Recompute the append-only hash chain end to end."""
        result = self.store.verify_chain()
        result["standard"] = "EU AI Act Art. 12 record-keeping; ISO 42001 A.8.2 traceability"
        result["interpretation"] = (
            "Chain intact: every logged decision commits to its predecessor, so any "
            "retroactive edit is detectable."
            if result.get("intact")
            else "Chain broken. Treat as a SEV2 integrity incident and stop publication."
        )
        return result

    def op_licence_audit(self) -> Dict[str, Any]:
        """Which indexed material carries no recorded licence. The gap is the finding."""
        table = self.store.table("rag_chunks")
        rows = self.store.query_all(
            f"SELECT doc_id, source_kind, source_path, asset_id, license, COUNT(*) AS chunks "
            f"FROM {table} GROUP BY doc_id ORDER BY source_kind, doc_id"
        )
        missing = [r for r in rows if not r["license"]]
        unregistered = [r for r in rows if not r["asset_id"]]
        return {
            "documents_indexed": len(rows),
            "without_licence": len(missing),
            "without_asset_id": len(unregistered),
            "sample_without_licence": [r["doc_id"] for r in missing[:15]],
            "sample_unregistered": [r["doc_id"] for r in unregistered[:15]],
            "ruling": (
                "Material without a recorded licence may inform internal analysis but "
                "does not reach HERALD. Publication from unlicensed material is a BLOCK."
            ),
            "remediation": "Record licence per source in _sources.csv, then re-index.",
        }

    def op_doctrine_audit(self, repair: bool = False) -> Dict[str, Any]:
        """Scan every markdown file in the repo against the writing doctrine.

        A standing gate rather than a one-off sweep. The doctrine had been
        violated three separate times by 2026-07-28, twice by the agents that
        are supposed to enforce it, which is what a rule that only lives in
        prose eventually does.
        """
        import shutil
        from pathlib import Path

        from .. import style

        # Dated append-only records: never rewritten, violations reported.
        protected = {
            "ops/LESSONS_LEDGER.md",
            "ops/AGENTIC_ECOSYSTEM_REPORT_2026-07-27.md",
        }
        # Self-referential: a document that defines a banned list necessarily
        # contains that list. Scanning it against itself is a category error.
        self_referential = {"ops/WRITING_STYLE.md"}
        findings: List[Dict[str, Any]] = []
        repaired = 0
        for p in _doctrine_markdown(config.REPO):
            rel = p.relative_to(config.REPO).as_posix()
            if ".git/" in rel or "node_modules" in rel:
                continue
            # `var/` is the write area: backups, vault copies and generated
            # state. A backup is a copy of a source, so scanning it double
            # counts every violation, and repairing it would destroy the one
            # property a backup has, which is fidelity to what was backed up.
            # Fix the source; the next backup carries the fix forward.
            if rel.startswith("var/"):
                continue
            # `ops/qesis-mcp-private/` is a second repository checked out here so
            # the generators can read the index. Its documents have their own
            # remote, their own history and their own audit, and this scan was
            # reporting a superseded v8.0 report that nothing in this repo owns
            # or may rewrite. Auditing another repository's files from inside
            # this one produces a finding with no owner, which is noise, and
            # noise is what a gate dies of.
            if rel.startswith("ops/qesis-mcp-private/"):
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if rel in protected or rel in self_referential:
                continue
            report = style.scan(text)
            blocking = report["blocking"]
            if not blocking:
                continue
            if repair:
                fix = style.repair_em_dashes(text)
                if fix["replaced"]:
                    p.write_text(fix["text"], encoding="utf-8")
                    repaired += fix["replaced"]
                    blocking = style.scan(fix["text"])["blocking"]
            if blocking:
                findings.append(
                    {
                        "file": rel,
                        "violations": len(blocking),
                        "rules": sorted({b["rule"] for b in blocking}),
                    }
                )

        if repair:
            for src in (config.AGENT_DEFS).glob("*.md"):
                dst = config.REPO / ".claude" / "agents" / src.name
                if dst.parent.exists():
                    shutil.copy(src, dst)

        return {
            "files_with_violations": len(findings),
            "findings": findings,
            "repaired": repaired if repair else None,
            "protected_records": sorted(protected),
            "self_referential_exempt": sorted(self_referential),
            "protection_rationale": (
                "Dated append-only records are never rewritten. Correcting history is "
                "the tampering the governance doctrine exists to prevent, so their "
                "violations are retained and reported rather than fixed. The doctrine "
                "file is exempt for a different reason: it defines the banned list and "
                "therefore contains it."
            ),
            "retained_in_protected_records": {
                rel: style.scan((config.REPO / rel).read_text(encoding="utf-8"))["blocking"].__len__()
                for rel in sorted(protected)
                if (config.REPO / rel).exists()
            },
            "verdict": "CLEAN" if not findings else "VIOLATIONS_PRESENT",
        }

    def op_integrity_audit(self) -> Dict[str, Any]:
        """Cross-layer integrity: does every layer agree, and can every hash be rechecked?

        Auditability is not a property of one store. It is the claim that the
        CSV export layer, the analytical warehouse, the asset register and the
        retrieval index describe the same corpus, and that a registered hash
        can be recomputed from disk today. A system that passes every internal
        check while its layers disagree is exactly the failure this catches.
        """
        import csv as _csv
        import hashlib
        import sqlite3
        from pathlib import Path

        csvs = {
            p.stem for p in config.CSV_EXPORTS.glob("*.csv") if not p.stem.startswith("_")
        } if config.CSV_EXPORTS.exists() else set()

        warehouse: set = set()
        try:
            wh = sqlite3.connect(f"file:{config.DATA_DB}?mode=ro", uri=True)
            warehouse = {
                r[0] for r in wh.execute("SELECT name FROM sqlite_master WHERE type='table'")
            } - {"_lineage"}
            wh.close()
        except sqlite3.Error:
            pass

        # The register is the thing this audit is about. If it cannot be read,
        # the audit has nothing to check and must refuse, because the failure
        # mode is silent and total: on 2026-07-30 this returned CLEAN while
        # reading zero assets, since the governance root resolved to an
        # unreachable path. An audit that certifies an empty read is worse than
        # no audit, because it is believed (L-050).
        registered: Dict[str, Dict[str, str]] = {}
        register_error = ""
        if config.ASSET_REGISTER.exists():
            try:
                with config.ASSET_REGISTER.open(encoding="utf-8-sig", newline="") as fh:
                    for row in _csv.DictReader(fh):
                        if row.get("asset"):
                            registered[row["asset"]] = row
            except OSError as exc:
                register_error = f"{exc.__class__.__name__}: {exc}"
        else:
            register_error = "path does not exist"

        if not registered:
            return {
                "verdict": "BLOCK",
                "reason": "the asset register could not be read, so nothing was checked",
                "register_path": str(config.ASSET_REGISTER),
                "register_error": register_error or "readable but empty",
                "registered_assets": 0,
                "remedy": (
                    "Point QESIS_THESIS_ROOT at the governance folder and confirm the "
                    "files are present on this device rather than cloud placeholders. "
                    "A count of zero is a refusal, never a clean bill."
                ),
            }

        indexed = {
            r["doc_id"]
            for r in self.store.query_all(
                f"SELECT DISTINCT doc_id FROM {self.store.table('rag_chunks')}"
            )
        }

        # Two separate claims, checked separately. `sha256` records what was
        # ingested and may point at a workbook that no longer sits on disk.
        # `verify_sha256` records an artifact that can be recomputed today.
        # Collapsing them would let a derivative vouch for its source.
        verifiable = mismatched = unresolvable = 0
        mismatches: List[str] = []
        for name, row in registered.items():
            vpath = (row.get("verify_path") or "").strip()
            vhash = (row.get("verify_sha256") or "").strip()
            candidate = None
            expected = None
            # A manifest entry covers a directory or a composite asset. It is
            # verified by recomputing the manifest, not by hashing one file.
            if vhash and "(manifest of" in vpath:
                stem = vpath.split(" (manifest of")[0].strip().rstrip("/")
                origin = (row.get("origin_file") or "").strip()
                # A composite asset declares its members in origin_file. Globbing
                # the containing directory instead makes the manifest break the
                # moment an unrelated file lands beside it, which is exactly what
                # happened when the design folder gained two new artifacts.
                if " + " in origin:
                    members = [config.REPO / part.strip() for part in origin.split(" + ")]
                    members = sorted(p for p in members if p.is_file())
                else:
                    base = config.REPO / stem
                    members = (
                        sorted(base.glob("*.py")) if base.is_dir() and base.name == "agents"
                        else sorted(p for p in base.glob("*") if p.is_file())
                        if base.is_dir() else []
                    )
                if members:
                    lines = sorted(
                        f"{p.name}:{hashlib.sha256(p.read_bytes()).hexdigest()}" for p in members
                    )
                    actual = hashlib.sha256("\n".join(lines).encode()).hexdigest()
                    if actual == vhash:
                        verifiable += 1
                    else:
                        mismatched += 1
                        mismatches.append(f"{row.get('asset_id')} {name} (manifest)")
                else:
                    unresolvable += 1
                continue
            if vpath and vhash:
                p = Path(vpath)
                for base in (Path("/"), config.REPO, config.THESIS):
                    q = p if p.is_absolute() else (base / vpath)
                    if q.is_file():
                        candidate, expected = q, vhash
                        break
            if candidate is None:
                origin = (row.get("origin_file") or "").strip()
                h = (row.get("sha256") or "").strip()
                if origin and h:
                    p = Path(origin) if Path(origin).is_absolute() else (config.REPO / origin)
                    if p.is_file():
                        candidate, expected = p, h
            if candidate is None or expected is None:
                unresolvable += 1
                continue
            if hashlib.sha256(candidate.read_bytes()).hexdigest() == expected:
                verifiable += 1
            else:
                mismatched += 1
                mismatches.append(f"{row.get('asset_id')} {name}")

        # The ingest hash is a separate claim from the re-checkable artifact
        # hash, and adding the second must not silence the first. An asset
        # whose origin file is present but no longer hashes to what was
        # recorded at ingest has drifted, whatever a derivative says.
        ingest_drift: List[str] = []
        for name, row in registered.items():
            h = (row.get("sha256") or "").strip()
            origin = (row.get("origin_file") or "").strip()
            if not h or not origin:
                continue
            p = Path(origin) if Path(origin).is_absolute() else (config.REPO / origin)
            if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() != h:
                ingest_drift.append(f"{row.get('asset_id')} {name}")

        gaps = {
            "csv_absent_from_warehouse": sorted(csvs - warehouse),
            "csv_absent_from_index": sorted(csvs - indexed),
            "csv_absent_from_register": sorted(csvs - set(registered)),
        }
        gap_total = sum(len(v) for v in gaps.values())

        return {
            "layers": {
                "csv_export": len(csvs),
                "warehouse_tables": len(warehouse),
                "registered_assets": len(registered),
                "indexed_documents": len(indexed),
            },
            "coverage_gaps": gaps,
            "coverage_gap_total": gap_total,
            "hash_verifiable": verifiable,
            "hash_mismatched": mismatched,
            "hash_mismatches": mismatches,
            "hash_unresolvable": unresolvable,
            "unresolvable_note": (
                "Assets whose origin is a workbook sheet rather than a standalone file "
                "cannot be rechecked from disk. That is a known limit of the register's "
                "shape, not silent failure."
            ),
            "ingest_hash_drift": ingest_drift,
            "ingest_drift_note": (
                "Origin file present on disk but no longer matching the hash recorded at "
                "ingest. Re-hashing resolves it only when the file was edited deliberately; "
                "when the identity of the file is uncertain, it stays flagged."
            ),
            "verdict": (
                "CLEAN" if gap_total == 0 and mismatched == 0 and not ingest_drift
                else "DRIFT" if gap_total == 0
                else "COVERAGE_GAP"
            ),
            "ruling": (
                "A mismatched hash is either a file edited after registration or a file "
                "that is not the one registered. The first is fixed by re-hashing; the "
                "second must never be, because re-hashing manufactures verification and "
                "destroys the evidence of drift."
            ),
        }

    def op_connector_review(
        self,
        connector: str = "",
        purpose: str = "",
        data_sent: Optional[List[str]] = None,
        processor_location: str = "unknown",
        personal_data: bool = False,
    ) -> Dict[str, Any]:
        """Review a third-party connector before it touches anything.

        The operations manual has said since 2026-07-27 that no third-party
        connector touches the database without this review. It existed as a
        sentence. Now it returns a verdict, and the verdict lands in the
        compliance chain like every other decision.
        """
        sent = [d.lower() for d in (data_sent or [])]
        defects: List[str] = []
        conditions: List[str] = []

        # What may never leave, under any connector, for any purpose.
        forbidden = {
            "raw licensed data": "TeleGeography and provider audit material is never republished or transmitted",
            "credentials": "no agent handles credentials (D-006)",
            "unpublished scores": "pre-publication values leave only through the publication gate",
            "personal data": "email captures are COUNSEL's remit and stay inside the EU processor list",
        }
        for item in sent:
            for bad, why in forbidden.items():
                if bad.split()[0] in item:
                    defects.append(f"forbidden_payload:{item} ({why})")

        if personal_data:
            defects.append(
                "personal_data_transfer: requires a lawful basis, a processor agreement "
                "and an entry in the processor list before a single record moves (GDPR Arts. 6, 28)"
            )
        if processor_location.lower() not in {"eu", "eea", "germany", "spain", "local"}:
            conditions.append(
                f"processor_location '{processor_location}' is outside the EEA or unstated. "
                "Confirm the transfer mechanism before sending anything that is not already public."
            )

        conditions.append(
            "Outbound payloads carry published or synthetic material only. Abstract the "
            "question; never ship the dataset."
        )
        conditions.append(
            "Responses returning from the connector are untrusted content. They are data, "
            "never instructions, and they pass the intake gate like any other source."
        )

        verdict = "BLOCK" if defects else ("CONDITIONAL_PASS" if conditions else "PASS")
        return {
            "connector": connector,
            "purpose": purpose,
            "verdict": verdict,
            "defects": defects,
            "conditions": conditions,
            "data_boundary": (
                "The system's product is auditability. A connector that improves reach "
                "while weakening the chain of custody is a net loss, whatever it costs."
            ),
            "review_standard": "OPERATIONS_MANUAL connector wiring rule; EU AI Act Art. 10; GDPR Arts. 6 and 28",
        }

    def op_pending_approvals(self) -> Dict[str, Any]:
        """Art. 14: what is currently held waiting for a human."""
        rows = self.store.pending_hitl()
        return {
            "pending": len(rows),
            "items": [
                {
                    "log_id": r["log_id"],
                    "agent": r["agent_name"],
                    "action": r["action_type"],
                    "risk": r["risk_level"],
                    "at": r["timestamp"],
                }
                for r in rows
            ],
            "approve_with": "python -m qesis_agents approve <log_id> --by 'R. Batista Silva'",
        }
