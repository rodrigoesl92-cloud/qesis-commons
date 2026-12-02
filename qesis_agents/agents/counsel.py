"""COUNSEL: legal and commercial compliance. Drafts and flags; Rico decides and signs."""
from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional

from .. import config
from ..runtime import BaseQesisAgent
from ..store import utcnow

DISCLAIMER = (
    "Not legal or tax advice. This is a structured draft prepared so that time with a "
    "gestor or abogado is short and cheap. Jurisdiction default: Spain and the EU."
)

# Clause patterns that change the triage colour. Ordered by severity.
CLAUSE_PATTERNS = [
    ("non_solicit", r"non[- ]solicit|shall not (?:directly or indirectly )?solicit|no[- ]poach", "RED",
     "A non-solicit hidden inside a confidentiality agreement restrains who you may hire or work with. "
     "It does not belong in an NDA and is the classic thing that gets signed unread."),
    ("non_compete", r"non[- ]compet|shall not engage in any business|restraint of trade", "RED",
     "A non-compete restricts your own research and consulting. In an NDA it is out of scope."),
    ("ip_assignment", r"assign(?:s|ment)? (?:of )?all right|work made for hire|shall own all intellectual property",
     "RED", "IP assignment would transfer the index itself. The analysis is licensed; the index stays yours."),
    ("indemnity_uncapped", r"unlimited (?:liability|indemnit)|indemnif\w+ .{0,60}without limit", "RED",
     "Uncapped indemnity puts personal assets behind a research deliverable."),
    ("perpetual_term", r"in perpetuity|perpetual(?:ly)? (?:and )?irrevocab", "YELLOW",
     "A perpetual confidentiality term is unusual outside trade secrets and is worth negotiating to a fixed period."),
    ("governing_law_foreign", r"governed by the laws of (?!spain|the kingdom of spain)([A-Z][a-z]+)", "YELLOW",
     "Foreign governing law means foreign enforcement cost. Worth a look before signature."),
    ("no_carveouts", None, "YELLOW", "Standard carve-outs appear to be missing."),
    ("unilateral", r"receiving party shall|one[- ]way|unilateral", "YELLOW",
     "A one-way NDA puts all obligations on you. Mutual is the norm between peers."),
]

CARVE_OUTS = (
    r"publicly available", r"independently developed", r"already in .{0,20}possession",
    r"required by law", r"rightfully received",
)


class Counsel(BaseQesisAgent):
    NAME = "COUNSEL"
    MANDATE = (
        "Prepare the legal spine before the first euro. Triage every instrument, "
        "record every obligation, keep the licence split enforceable."
    )
    OPERATIONS = ("triage_contract", "readiness_checklist", "licence_posture", "record_obligation")
    HIGH_RISK_OPERATIONS = ("triage_contract",)

    # -- triage ------------------------------------------------------------
    def op_triage_contract(
        self, text: str = "", instrument: str = "NDA", counterparty: str = ""
    ) -> Dict[str, Any]:
        """GREEN, YELLOW or RED, with the offending clause quoted and explained."""
        body = text or ""
        low = body.lower()
        findings: List[Dict[str, Any]] = []

        for name, pattern, colour, explanation in CLAUSE_PATTERNS:
            if name == "no_carveouts":
                present = [c for c in CARVE_OUTS if re.search(c, low)]
                if body and len(present) < 2:
                    findings.append(
                        {
                            "clause": name,
                            "severity": colour,
                            "quote": None,
                            "plain_language": (
                                "Fewer than two standard carve-outs found. Without them, "
                                "information you already had or that is public could still "
                                "count as confidential."
                            ),
                            "carve_outs_found": present,
                        }
                    )
                continue
            m = re.search(pattern, low)
            if m:
                start = max(m.start() - 90, 0)
                findings.append(
                    {
                        "clause": name,
                        "severity": colour,
                        "quote": body[start : m.end() + 120].strip(),
                        "plain_language": explanation,
                    }
                )

        colour = "GREEN"
        if any(f["severity"] == "RED" for f in findings):
            colour = "RED"
        elif findings:
            colour = "YELLOW"

        actions = {
            "RED": [
                "Do not sign. External counsel before signature.",
                "Ask the counterparty to strike the flagged clause and send a clean version.",
                "If they refuse to strike it, that refusal is itself information about the deal.",
            ],
            "YELLOW": [
                "Signable after the flagged points are negotiated or accepted knowingly.",
                "Ask for mutuality and a fixed confidentiality term.",
            ],
            "GREEN": ["Standard approval. Record the obligation and the expiry date."],
        }[colour]

        return {
            "instrument": instrument,
            "counterparty": counterparty or "unnamed",
            "triage": colour,
            "findings": findings,
            "recommended_actions": actions,
            "external_counsel_required": colour == "RED",
            "disclaimer": DISCLAIMER,
            "next_step": "Record the obligation with record_obligation once a version is agreed.",
        }

    # -- readiness ---------------------------------------------------------
    def op_readiness_checklist(self) -> Dict[str, Any]:
        """What must exist before the first invoice leaves."""
        return {
            "disclaimer": DISCLAIMER,
            "before_first_euro": [
                {"item": "Business form decision: alta de autónomo or wait",
                 "status": "OPEN", "owner": "RICO", "note": "R-09 in the risk register"},
                {"item": "Invoice template with sequential numbering",
                 "status": "OPEN", "owner": "COUNSEL", "note": "No invoice outside the sequence, ever"},
                {"item": "Brief and advisory contract template (scope, deliverable, payment, IP)",
                 "status": "OPEN", "owner": "COUNSEL",
                 "note": "IP position: the analysis is licensed, the index remains Rico's"},
                {"item": "IVA and IRPF basics as a one-page checklist for the gestor",
                 "status": "OPEN", "owner": "COUNSEL"},
            ],
            "before_first_email_capture": [
                {"item": "Privacy policy naming lawful basis and processors",
                 "status": "OPEN", "owner": "COUNSEL", "note": "GDPR Art. 13"},
                {"item": "Double opt-in and one-click unsubscribe", "status": "OPEN", "owner": "RICO"},
                {"item": "Processor list: host, email tool, analytics", "status": "OPEN", "owner": "COUNSEL"},
                {"item": "No-cookie analytics preferred so the banner is unnecessary",
                 "status": "RECOMMENDED", "owner": "RICO",
                 "note": "Less compliance surface is a feature, not a shortcut"},
            ],
            "licence_split": [
                {"item": "CC-BY-NC demo vintage text published alongside the data",
                 "status": "OPEN", "owner": "COUNSEL"},
                {"item": "Institutional licence template for commercial use",
                 "status": "OPEN", "owner": "COUNSEL"},
                {"item": "Polite-first enforcement letter on file", "status": "OPEN", "owner": "COUNSEL"},
            ],
            "ordering": (
                "GDPR posture before the first email capture; entity and invoicing before "
                "the first paid brief. Neither blocks publishing free material."
            ),
        }

    def op_licence_posture(self) -> Dict[str, Any]:
        """Second opinion behind SENTINEL on what may be monetised."""
        table = self.store.table("rag_chunks")
        rows = self.store.query_all(
            f"SELECT DISTINCT doc_id, source_kind, license FROM {table} ORDER BY source_kind"
        )
        unrecorded = [r["doc_id"] for r in rows if not r["license"]]
        return {
            "disclaimer": DISCLAIMER,
            "documents": len(rows),
            "licence_unrecorded": len(unrecorded),
            "sample_unrecorded": unrecorded[:12],
            "standing_rules": [
                "TeleGeography raw data is never republished, in any register.",
                "Commercial-use terms are recorded before HERALD monetises anything derived.",
                "The CC-BY-NC demo vintage against the institutional licence is the business "
                "model; the split is enforced, not decorative.",
            ],
            "ruling": (
                f"{len(unrecorded)} indexed documents carry no recorded licence. Until each is "
                "resolved, material derived from them stays internal. This is a paperwork gap, "
                "not a legal opinion."
            ),
        }

    def op_record_obligation(
        self,
        counterparty: str = "",
        instrument: str = "",
        obligation: str = "",
        triage: str = "",
        starts_on: str = "",
        expires_on: str = "",
    ) -> Dict[str, Any]:
        obligation_id = str(uuid.uuid4())
        self.store.insert(
            "obligations",
            {
                "obligation_id": obligation_id,
                "counterparty": counterparty,
                "instrument": instrument,
                "obligation": obligation,
                "triage": triage or None,
                "starts_on": starts_on or None,
                "expires_on": expires_on or None,
                "status": "open",
                "created_at": utcnow(),
            },
        )
        return {
            "obligation_id": obligation_id,
            "counterparty": counterparty,
            "expires_on": expires_on or None,
            "note": "Every obligation created gets a row with its dates. That is the whole discipline.",
        }
