"""schema.org JSON-LD for the public surfaces.

Emitted by the generators, never pasted into HTML. A hand-written block drifts
from the data it describes within one vintage, and the drift is invisible
because nobody reads JSON-LD in a browser. Generating it means the version, the
axis list and the licence come from the same place the page's numbers do, and
the `json_ld` render gate refuses a page whose block names a vintage other than
the one being built.

Two shapes:

  Dataset            the index itself: what is measured, by whom, under what
                     licence, at which version.
  ScholarlyArticle   the method page: an argument about how the measurement is
                     made, which is a different object from the measurement.

Both carry `creator` with an ORCID, because an identifier that resolves is the
difference between attribution and a name in a footer.

No statistic appears in any description here. Descriptions state what the thing
is and where its terms are defined; the numbers live on the page, next to their
sources, where a reader can check them.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from . import config

ORCID = "https://orcid.org/0009-0007-0993-8408"
AUTHOR_NAME = "Rodrigo Batista Silva"
AFFILIATION = "ESIC University"

# Set once. Every canonical URL in the ecosystem derives from it.
PUBLIC_ORIGIN = "https://qesis.eu"

LICENSE_URL = "https://creativecommons.org/licenses/by-nc/4.0/"
LICENSE_NAME = "CC BY-NC 4.0"

CITATION = (
    "Batista Silva, R. (2026). Ontological Blind-Spots: Hybrid War, Imperial "
    "Decline, and the Polycrisis No One Can Exit. ESIC University."
)

# Each axis becomes a PropertyValue. `unitText` states the scale so a consumer
# does not have to infer it, and the description says what is measured rather
# than how any state scores.
AXIS_DEFINITIONS = {
    "WSE": ("Water Stress Exposure",
            "Exposure of digital infrastructure siting to catchment water stress."),
    "CSE": ("Cable Stress Exposure",
            "Exposure arising from submarine cable route and landing concentration."),
    "REE": ("Rare Earth Element Stress",
            "Exposure to concentration in rare earth supply relevant to hardware."),
    "FPE": ("Foreign Platform Exposure",
            "Share of platform capacity provided from outside the jurisdiction."),
    "ODI": ("Operator Dependency Index",
            "Concentration of infrastructure operation among few providers."),
    "RGD": ("Region Density",
            "Normalised count of active cloud regions (renamed from CRD under D-049)."),
    "ESE": ("Electricity Stress Exposure",
            "Exposure of infrastructure to electricity cost, carbon and reliability."),
}


def _author() -> Dict[str, Any]:
    return {
        "@type": "Person",
        "name": AUTHOR_NAME,
        "identifier": ORCID,
        "@id": ORCID,
        "affiliation": {"@type": "Organization", "name": AFFILIATION},
    }


def _variables() -> List[Dict[str, str]]:
    return [
        {
            "@type": "PropertyValue",
            "name": f"{code} {name}",
            "description": desc,
            "unitText": "index score, 0 to 100, higher is more exposed",
        }
        for code, (name, desc) in AXIS_DEFINITIONS.items()
    ]


def dataset(vintage: str, country_count: int, canonical: str) -> Dict[str, Any]:
    """The index as a Dataset. `version` is the vintage being built, always."""
    return {
        "@context": "https://schema.org",
        "@type": "Dataset",
        "name": "QESIS+ substrate sovereignty index",
        "alternateName": "Quantitative Epistemic Sovereignty Index Stack",
        "description": (
            "Seven-axis measurement of substrate sovereignty exposure across "
            f"{country_count} states. Each axis is defined in the methodology and "
            "each score traces to a named source, a licence and a hash. States "
            "below the coverage threshold are published as gaps rather than "
            "imputed."
        ),
        "url": canonical,
        "version": vintage,
        "creator": _author(),
        "publisher": _author(),
        "license": LICENSE_URL,
        "conditionsOfAccess": (
            f"{LICENSE_NAME}. Commercial use requires an institutional licence."
        ),
        "isAccessibleForFree": True,
        "inLanguage": "en",
        "keywords": [
            "substrate sovereignty", "digital sovereignty", "critical infrastructure",
            "international political economy", "fuzzy-set QCA", "EU AI Act",
            "ISO 42001", "data provenance",
        ],
        "variableMeasured": _variables(),
        "measurementTechnique": (
            "Composite index under declared axis weights, with a coverage "
            "threshold below which a state is reported as an epistemic gap. "
            "Configurational analysis by fuzzy-set QCA."
        ),
        "citation": CITATION,
        "creativeWorkStatus": "Published",
    }


def scholarly_article(vintage: str, canonical: str, dataset_url: str) -> Dict[str, Any]:
    """The method page as an argument, distinct from the measurement it describes."""
    return {
        "@context": "https://schema.org",
        "@type": "ScholarlyArticle",
        "headline": "Rebuild the finding yourself: configurational method for substrate sovereignty",
        "name": "QESIS+ method and fsQCA playground",
        "description": (
            "Why substrate sovereignty is analysed configurationally rather than "
            "by regression, and how to reproduce the published solution under "
            "different calibration assumptions. The analysis engine runs in the "
            "reader's browser, so the result can be checked rather than trusted."
        ),
        "url": canonical,
        "author": _author(),
        "publisher": _author(),
        "license": LICENSE_URL,
        "inLanguage": "en",
        "version": vintage,
        "isBasedOn": {
            "@type": "Dataset",
            "name": "QESIS+ substrate sovereignty index",
            "url": dataset_url,
            "version": vintage,
        },
        "citation": CITATION,
        "about": [
            {"@type": "Thing", "name": "Fuzzy-set qualitative comparative analysis"},
            {"@type": "Thing", "name": "Critical infrastructure sovereignty"},
            {"@type": "Thing", "name": "International political economy"},
        ],
        "creativeWorkStatus": "Published",
    }


def render(*blocks: Dict[str, Any]) -> str:
    """Serialise one or more blocks into script tags for the page head.

    `</script>` inside a string would close the tag early and break the page, so
    the forward slash is escaped. This is the failure that makes JSON-LD look
    like it works locally and break on the first quoted URL.
    """
    out = []
    for b in blocks:
        text = json.dumps(b, indent=2, ensure_ascii=False).replace("</", "<\\/")
        out.append(f'<script type="application/ld+json">\n{text}\n</script>')
    return "\n".join(out)


def canonical_for(page: str) -> str:
    """One origin, one place to change it."""
    page = page.lstrip("/")
    return PUBLIC_ORIGIN if page in ("", "index.html") else f"{PUBLIC_ORIGIN}/{page}"
