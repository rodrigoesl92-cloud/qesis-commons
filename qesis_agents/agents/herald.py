"""HERALD: content, funnel, leads. Works only from cleared material.

On lead generation and honesty. A lead register is worthless if the names in
it were invented, and inventing them is the single fastest way to destroy the
credibility this operation sells. So `op_lead_scan` builds leads from two real
inputs only: the exposure data, and a curated list of institutions whose
public remit covers substrate sovereignty. It never invents a contact, a
relationship, or an adoption claim. Contact resolution is SCOUT's job, marked
explicitly on every row.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional

from .. import config, style
from ..runtime import BaseQesisAgent, QesisAgentError
from ..store import utcnow

# Real, publicly constituted bodies whose published remit covers this material.
# Nothing is claimed about them beyond that remit. SCOUT verifies before contact.
TARGET_INSTITUTIONS = [
    {"organisation": "European Commission, DG CONNECT", "segment": "policy", "country": "EU",
     "remit": "digital infrastructure, connectivity and cloud policy"},
    {"organisation": "ENISA", "segment": "policy", "country": "EU",
     "remit": "network and information security, submarine cable resilience"},
    {"organisation": "Bruegel", "segment": "think_tank", "country": "BEL",
     "remit": "European economic policy, technology sovereignty"},
    {"organisation": "Stiftung Wissenschaft und Politik (SWP)", "segment": "think_tank", "country": "DEU",
     "remit": "international security, infrastructure geopolitics"},
    {"organisation": "Real Instituto Elcano", "segment": "think_tank", "country": "ESP",
     "remit": "Spanish and European strategic studies"},
    {"organisation": "Clingendael Institute", "segment": "think_tank", "country": "NLD",
     "remit": "geoeconomics, critical infrastructure"},
    {"organisation": "IISS", "segment": "think_tank", "country": "GBR",
     "remit": "strategic studies, undersea infrastructure security"},
    {"organisation": "OECD Directorate for Science, Technology and Innovation", "segment": "institutional",
     "country": "INT", "remit": "digital economy measurement"},
    {"organisation": "International Telecommunication Union", "segment": "institutional", "country": "INT",
     "remit": "connectivity indices, ICT development"},
    {"organisation": "Euractiv", "segment": "media", "country": "EU",
     "remit": "EU policy journalism, tech sovereignty desk"},
    {"organisation": "Politico Europe", "segment": "media", "country": "EU",
     "remit": "EU technology and infrastructure policy coverage"},
]

REGISTERS = ("academic", "linkedin", "social", "newsletter", "outreach")

# An EU body has no remit over a Gulf state. The first lead run paired DG
# CONNECT and ENISA with Bahrain and Saudi Arabia purely because those states
# score highest on exposure, which is how a lead register becomes noise.
EU_EEA = {
    "AUT", "BEL", "BGR", "HRV", "CYP", "CZE", "DNK", "EST", "FIN", "FRA", "DEU",
    "GRC", "HUN", "IRL", "ITA", "LVA", "LTU", "LUX", "MLT", "NLD", "POL", "PRT",
    "ROU", "SVK", "SVN", "ESP", "SWE", "ISL", "LIE", "NOR",
}


def _in_scope(institution_country: str, iso3: str) -> bool:
    """Does this body's jurisdiction actually cover this state?"""
    if institution_country == "INT":
        return True
    if institution_country == "EU":
        return iso3 in EU_EEA
    return institution_country == iso3


class Herald(BaseQesisAgent):
    NAME = "HERALD"
    MANDATE = (
        "Turn cleared findings into artifacts people cite and pay for. Four registers, "
        "one argument each, every number carrying its vintage."
    )
    OPERATIONS = ("draft", "lead_scan", "seo_page_plan", "artifact_ladder")
    HIGH_RISK_OPERATIONS = ("draft", "artifact_ladder")

    def _dataset(self) -> Dict[str, Any]:
        if not config.QESIS_V8_JSON.exists():
            raise QesisAgentError(f"Dataset missing at {config.QESIS_V8_JSON}", code=503)
        return json.loads(config.QESIS_V8_JSON.read_text(encoding="utf-8"))

    # -- content -----------------------------------------------------------
    def op_draft(
        self,
        finding: str = "",
        register: str = "linkedin",
        number: str = "",
        asset_refs: Optional[List[str]] = None,
        vintage: str = config.CANONICAL_VINTAGE,
        coverage_note: str = "",
    ) -> Dict[str, Any]:
        """Draft in one register, then run the doctrine scanner over the result.

        The scanner runs on HERALD's own output before SENTINEL ever sees it.
        Self-checking is not a substitute for the gate; it is how the gate stops
        being a bottleneck.
        """
        if register not in REGISTERS:
            raise QesisAgentError(f"Unknown register '{register}'. Known: {list(REGISTERS)}", 400)
        if not finding.strip():
            raise QesisAgentError("A draft needs a finding. HERALD does not invent findings.", 422)

        refs = asset_refs or []
        cov = coverage_note or "coverage and gaps travel with the number"

        if register == "academic":
            body = (
                f"{finding} The measurement rests on the QESIS+ {vintage} vintage, where "
                f"{number or 'the reported value'} is derived under the declared axis "
                f"weights and the Binary Integrity Guard coverage threshold of "
                f"{config.BIG_COVERAGE_GATE}. States falling below that threshold are "
                f"reported as epistemic gaps rather than imputed, so the sample is smaller "
                f"than the universe by design. Source assets: {', '.join(refs) or 'to be cited'}. "
                f"Note on limits: {cov}."
            )
        elif register == "linkedin":
            body = (
                f"{finding}\n\n"
                f"The figure is {number or 'in the dataset'}, measured on the QESIS+ {vintage} "
                f"vintage across a 35 state sample. What makes it usable is not the number "
                f"itself but what sits under it: every score traces to a named source, a hash "
                f"and a licence, and every state without sufficient coverage is published as a "
                f"gap instead of being filled with a plausible estimate.\n\n"
                f"Most sovereignty indices quietly impute their missing values. This one "
                f"reports them. That choice costs sample size and buys the only thing an index "
                f"of this kind can sell, which is the ability to check it.\n\n"
                f"Assets: {', '.join(refs) or 'see methodology'}. {cov}."
            )
        elif register == "social":
            body = f"{finding} {number or ''} QESIS+ {vintage}, {cov}.".strip()
        elif register == "newsletter":
            body = (
                f"What changed since the last issue: {finding}\n\n"
                f"The number to hold onto is {number or 'in the table below'}, on the "
                f"{vintage} vintage. {cov.capitalize()}. Assets: {', '.join(refs) or 'see methodology'}."
            )
        else:  # outreach
            body = (
                f"Your exposure first, our product second. {finding}\n\n"
                f"The figure is {number or 'in the attached one-pager'} on the QESIS+ {vintage} "
                f"vintage, with the source trail attached. If it is useful I can send the "
                f"country sheet this week. Assets: {', '.join(refs) or 'see methodology'}."
            )

        report = style.scan(body, register=register)
        artifact_id = str(uuid.uuid4())
        self.store.insert(
            "content_artifacts",
            {
                "artifact_id": artifact_id,
                "register": register,
                "title": finding[:120],
                "body": body,
                "finding_id": None,
                "style_verdict": report["verdict"],
                "style_hits": json.dumps(
                    {"blocking": report["blocking"], "advisory": report["advisory"]}
                ),
                "created_at": utcnow(),
            },
        )
        return {
            "artifact_id": artifact_id,
            "register": register,
            "body": body,
            "self_check": report,
            "routed_to": "SENTINEL",
            "note": (
                "Draft held for the publication gate. HERALD does not publish; "
                "SENTINEL clears and Rico decides."
            ),
        }

    def op_artifact_ladder(self, finding: str = "", number: str = "", asset_refs: Optional[List[str]] = None) -> Dict[str, Any]:
        """One finding, three registers. The ladder from the mandate."""
        out = {}
        for reg in ("academic", "linkedin", "social"):
            out[reg] = self.op_draft(
                finding=finding, register=reg, number=number, asset_refs=asset_refs
            )
        worst = "PASS"
        for r in out.values():
            v = r["self_check"]["verdict"]
            if v == "BLOCK" or (v == "REVIEW" and worst == "PASS"):
                worst = v
        return {"finding": finding, "rungs": out, "worst_verdict": worst}

    # -- funnel ------------------------------------------------------------
    def op_lead_scan(self, top_n: int = 8, min_exposure: float = 0.0) -> Dict[str, Any]:
        """Build the lead register from exposure data and public institutional remit."""
        data = self._dataset()
        countries = data["countries"]

        ranked = sorted(
            (
                (iso, c["name"], c["composite"], c.get("axes") or {})
                for iso, c in countries.items()
                if c.get("composite") is not None and c["composite"] >= min_exposure
            ),
            key=lambda t: t[2],
            reverse=True,
        )[:top_n]

        created: List[Dict[str, Any]] = []
        for iso, name, composite, axes in ranked:
            present = {k: v for k, v in axes.items() if v is not None}
            binding = max(present, key=present.get) if present else None
            hook = (
                f"{name} carries composite substrate exposure {composite:.1f} on the QESIS+ "
                f"{data.get('vintage', config.CANONICAL_VINTAGE)} vintage"
                + (
                    f", with {config.AXIS_NAMES.get(binding, binding)} as the binding "
                    f"constraint at {present[binding]:.1f}."
                    if binding
                    else "."
                )
            )
            for inst in TARGET_INSTITUTIONS:
                if not _in_scope(inst["country"], iso):
                    continue
                score = round(
                    min(composite / 100.0, 1.0) * 0.6
                    + (0.25 if inst["segment"] in {"policy", "institutional"} else 0.15)
                    + (0.15 if inst["country"] == iso else 0.0),
                    3,
                )
                lead_id = str(uuid.uuid4())
                row = {
                    "lead_id": lead_id,
                    "organisation": inst["organisation"],
                    "segment": inst["segment"],
                    "country": iso,
                    "hook_finding": hook,
                    "hook_metric": f"composite={composite:.1f}"
                    + (f"; {binding}={present[binding]:.1f}" if binding else ""),
                    "score": score,
                    "score_basis": (
                        "0.6 x normalised composite exposure + segment weight "
                        "(policy/institutional 0.25, other 0.15) + 0.15 country match"
                    ),
                    "status": "unverified_profile",
                    "evidence": json.dumps(
                        {
                            "public_remit": inst["remit"],
                            "dataset": str(config.QESIS_V8_JSON),
                            "vintage": data.get("vintage"),
                            "contact_resolved": False,
                            "warning": "No contact, relationship or interest is claimed. "
                            "SCOUT verifies remit and public contact route before outreach.",
                        }
                    ),
                    "created_by": self.NAME,
                    "created_at": utcnow(),
                }
                self.store.insert("leads", row)
                created.append({k: row[k] for k in ("lead_id", "organisation", "segment", "country", "score")})

        created.sort(key=lambda r: r["score"], reverse=True)
        return {
            "leads_created": len(created),
            "top_leads": created[:15],
            "countries_scanned": [f"{iso} ({name})" for iso, name, _, _ in ranked],
            "integrity_note": (
                "Every row is a target profile derived from published institutional remit "
                "and measured exposure. No contact details, no relationships and no interest "
                "have been invented. Outreach requires SCOUT verification and COUNSEL's GDPR "
                "posture first."
            ),
        }

    def op_seo_page_plan(self, top_n: int = 10) -> Dict[str, Any]:
        """One page per search intent, fed from the database rather than hand-written."""
        data = self._dataset()
        pages = []
        for iso, c in list(data["countries"].items())[:top_n]:
            pages.append(
                {
                    "url": f"/country/{iso.lower()}",
                    "search_intent": f"how exposed is {c['name']} digital infrastructure",
                    "h1": f"{c['name']}: substrate sovereignty exposure",
                    "meta": (
                        f"Seven-axis substrate exposure for {c['name']} on the QESIS+ "
                        f"{data.get('vintage')} vintage, with the full source trail."
                    ),
                    "schema_org": "Dataset",
                    "internal_links": [f"/axis/{a.lower()}" for a in config.AXES] + ["/methodology"],
                    "data_source": "generated from the database, never hand-typed numbers",
                }
            )
        return {
            "pages_planned": len(pages),
            "pages": pages,
            "rule": "One page, one search intent. The methodology page is the citation anchor.",
        }
