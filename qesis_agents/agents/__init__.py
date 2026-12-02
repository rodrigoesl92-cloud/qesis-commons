"""The six agents, as deployable Agent Runtime classes.

Six workers plus an orchestrator sits at the top of the healthy envelope that
production practice supports, so the registry is closed: a seventh agent must
displace an existing one (R-12, D-019). The registry is the central agent
inventory ISO 42001 asks for, with purpose, owner and data access recorded in
one place rather than scattered across prose.
"""
from __future__ import annotations

from typing import Dict, Type

from ..runtime import BaseQesisAgent
from .scout import Scout
from .sentinel import Sentinel
from .analyst import Analyst
from .architect import Architect
from .herald import Herald
from .counsel import Counsel

REGISTRY: Dict[str, Type[BaseQesisAgent]] = {
    "SCOUT": Scout,
    "SENTINEL": Sentinel,
    "ANALYST": Analyst,
    "ARCHITECT": Architect,
    "HERALD": Herald,
    "COUNSEL": Counsel,
}

#: Agent inventory. Purpose, owner, data reach, web exposure.
INVENTORY = [
    {
        "agent": "SCOUT",
        "purpose": "Research and collection, refresh monitoring",
        "owner": "R. Batista Silva",
        "data_access": "read: corpus, refresh schedule; write: intake_packages",
        "web_facing": True,
        "risk_default": "MEDIUM",
    },
    {
        "agent": "SENTINEL",
        "purpose": "Integrity gate, security, EU AI Act and ISO 42001 conformity",
        "owner": "R. Batista Silva",
        "data_access": "read: everything; write: verdicts, compliance_log",
        "web_facing": False,
        "risk_default": "MEDIUM",
    },
    {
        "agent": "ANALYST",
        "purpose": "Correlation, fsQCA, epistemic classification",
        "owner": "R. Batista Silva",
        "data_access": "read: corpus and dataset; write: findings, fsqca tables",
        "web_facing": False,
        "risk_default": "MEDIUM",
    },
    {
        "agent": "ARCHITECT",
        "purpose": "Documentation, reports, register hygiene, KPI custody",
        "owner": "R. Batista Silva",
        "data_access": "read: everything; write: ops reports, tasks",
        "web_facing": False,
        "risk_default": "LOW",
    },
    {
        "agent": "HERALD",
        "purpose": "Content, SEO, funnel, lead generation",
        "owner": "R. Batista Silva",
        "data_access": "read: cleared findings only; write: content_artifacts, leads",
        "web_facing": True,
        "risk_default": "HIGH",
    },
    {
        "agent": "COUNSEL",
        "purpose": "Legal, commercial compliance, licensing, obligations",
        "owner": "R. Batista Silva",
        "data_access": "read: governance and contracts; write: obligations",
        "web_facing": False,
        "risk_default": "HIGH",
    },
]

__all__ = ["REGISTRY", "INVENTORY", "Scout", "Sentinel", "Analyst", "Architect", "Herald", "Counsel"]
