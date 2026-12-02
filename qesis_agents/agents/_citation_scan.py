"""D-051. The citation_scan operation body, mixed into SCOUT.

Kept in its own module because it is long and because the honest half of it is
an argument, not a computation, and that argument deserves to be readable.

Two halves, held apart on purpose.

The controllable half is measured here: every canonical address resolves to a
page that exists, carries structured data that parses, and names the vintage it
was built from. A surface that is live and describes itself wrongly is worse
than one that is not live, because it gets cited wrongly and the wrong version
propagates further than the right one.

The uncontrollable half is whether an assistant actually names this work when
asked one of the probe queries. No agent here can observe that: this runtime
has no web access. Inventing a citation count would be the single most damaging
thing the system could do to the credibility it exists to establish, so
observations are supplied by a human who ran the probes, recorded verbatim, and
reported as observed or absent. The operation tracks the cycle and refuses to
fill the gap.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from .. import config
from ..store import utcnow
from ..structured_data import PUBLIC_ORIGIN, canonical_for

LD_RE = re.compile(r"<script[^>]+ld\+json[^>]*>(.*?)</script>", re.S | re.I)
CANON_RE = re.compile(r'<link rel="canonical" href="([^"]+)"')
SURFACES = ("index.html", "method.html", "console.html")


def _check_surface(name: str) -> Dict[str, Any]:
    path = config.REPO / "site" / name
    canonical = canonical_for(name)
    if not path.is_file():
        return {"surface": name, "state": "ABSENT",
                "note": "not generated; run the builder"}

    text = path.read_text(encoding="utf-8", errors="ignore")
    parsed, versions, malformed = [], [], 0
    for block in LD_RE.findall(text):
        try:
            node = json.loads(block.replace(r"<\/", "</"))
        except json.JSONDecodeError:
            malformed += 1
            continue
        parsed.append(node)
        if node.get("version"):
            versions.append(node["version"])

    declared = CANON_RE.search(text)
    in_page = declared.group(1) if declared else None
    return {
        "surface": name,
        "state": "OK" if parsed and not malformed else "DEFECT",
        "structured_data_blocks": len(parsed) + malformed,
        "malformed_blocks": malformed,
        "versions_declared": sorted(set(versions)),
        "canonical_in_page": in_page,
        "canonical_expected": canonical,
        "canonical_agrees": in_page == canonical,
    }


def citation_scan(agent, observations: Optional[List[Dict[str, Any]]] = None,
                  today: str = "") -> Dict[str, Any]:
    ref = date.fromisoformat(today) if today else date.today()

    surfaces = [_check_surface(n) for n in SURFACES]
    defects = [s for s in surfaces
               if s.get("state") != "OK" or not s.get("canonical_agrees", True)]

    log_path = config.OPS / "CITATION_LOG.json"
    log: Dict[str, Any] = {"scans": []}
    if log_path.is_file():
        try:
            log = json.loads(log_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            log = {"scans": []}

    last = log["scans"][-1]["scanned_at"][:10] if log["scans"] else None
    due_on = (date.fromisoformat(last) + timedelta(days=agent.CITATION_SCAN_DAYS)
              if last else ref)

    log["scans"].append({
        "scanned_at": utcnow(),
        "vintage": config.CANONICAL_VINTAGE,
        "surfaces": surfaces,
        "probes": list(agent.CITATION_PROBES),
        "observations": observations or [],
        "observation_source": ("human, probes run manually" if observations
                               else "none supplied this scan"),
    })
    log_path.write_text(json.dumps(log, indent=1, default=str), encoding="utf-8")

    cited = [o for o in (observations or []) if o.get("named_the_work")]
    return {
        "as_of": ref.isoformat(),
        "origin": PUBLIC_ORIGIN,
        "surfaces_checked": len(surfaces),
        "surface_defects": defects,
        "probe_count": len(agent.CITATION_PROBES),
        "probes": list(agent.CITATION_PROBES),
        "observations_supplied": len(observations or []),
        "observations_naming_the_work": len(cited),
        "citation_rate": (f"{len(cited)} of {len(observations)}" if observations
                          else "not observed this scan"),
        "last_scan": last,
        "next_due": due_on.isoformat(),
        "overdue": ref >= due_on,
        "cadence_days": agent.CITATION_SCAN_DAYS,
        "log": str(log_path),
        "verdict": ("SURFACE_DEFECT" if defects
                    else "OBSERVATIONS_MISSING" if not observations
                    else "OK"),
        "honesty_note": (
            "The surface half is measured. The citation half is only as good as the "
            "observations supplied: this runtime has no web access, and a fabricated "
            "citation count would damage the credibility the work exists to establish. "
            "Absent observations are reported as absent, never estimated."
        ),
        "how_to_supply": (
            "Run each probe against an assistant, then pass observations as a list of "
            "{probe, assistant, named_the_work, quote}."
        ),
        "_provenance": [{
            "origin_url": str(config.REPO / "site"),
            "publisher": "QESIS+ generated surfaces",
            "license": "internal:QESIS+ governance",
            "retrieved_at": utcnow(),
        }],
    }
