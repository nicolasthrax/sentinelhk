"""Which Hong Kong guidance each SentinelHK rule maps to.

The mapping is computed at display time from the rule IDs stored in the audit log, so it can be
corrected without touching the hash chain. It records where a control comes from. It is a
prototype mapping for discussion, not a legal opinion and not a claim of compliance.

Sources (read for this mapping; see docs/RESEARCH.md for the reading notes):
  HKMA-SG  HKMA, Supervisory Guidance for Responsible Adoption of Artificial Intelligence,
           Annex A (15 Oct 2026), part of the "ART" framework (Accountability, Resilience, Trust)
  HKMA-DP  HKMA, Discussion Paper on Agentic A.I. Governance in the Banking Sector (Nov 2026).
           Preliminary views for comment (due 1 Feb 2027); it creates no new obligations.
  PCPD     PCPD, Protecting Personal Data Privacy in the Use of Agentic AI (25 Aug 2026),
           as summarised in the PCPD press release
  PDPO     Personal Data (Privacy) Ordinance (Cap. 486), Data Protection Principles
"""
from __future__ import annotations

SOURCES = {
    "HKMA-SG": {
        "short": "HKMA Supervisory Guidance",
        "title": "HKMA, Supervisory Guidance for Responsible Adoption of Artificial Intelligence, Annex A (15 Oct 2026)",
        "url": "https://brdr.hkma.gov.hk/eng/doc-ldg/docId/getPdf/20261015-2-EN/20261015-2-EN.pdf",
    },
    "HKMA-DP": {
        "short": "HKMA agentic AI paper",
        "title": "HKMA, Discussion Paper on Agentic A.I. Governance in the Banking Sector (Nov 2026; comments due 1 Feb 2027)",
        "url": "https://www.hkma.gov.hk/media/eng/doc/key-information/press-release/2026/20261102e3a1.pdf",
    },
    "PCPD": {
        "short": "PCPD agentic AI guidance",
        "title": "PCPD, Protecting Personal Data Privacy in the Use of Agentic AI (25 Aug 2026)",
        "url": "https://www.pcpd.org.hk/english/news_events/media_statements/press_20260825.html",
    },
    "PDPO": {
        "short": "PDPO",
        "title": "Personal Data (Privacy) Ordinance (Cap. 486), Data Protection Principles",
        "url": "https://www.pcpd.org.hk/english/data_privacy_law/6_data_protection_principles/principles.html",
    },
}

# clause id -> (source, reference, what it says, in brief)
CLAUSES = {
    "SG-A2": ("HKMA-SG", "Principle A2", "human oversight with risk-based triggers for human approval or intervention"),
    "SG-A3": ("HKMA-SG", "Principle A3", "inventory of AI use cases; restrict use outside it"),
    "SG-R4": ("HKMA-SG", "Principle R4", "kill switch, auditable records and adversarial testing"),
    "SG-R5": ("HKMA-SG", "Principle R5", "mask personal data or use pseudonymous identifiers; guard against prompt injection; "
                                          "do not rely solely on model instructions or filters"),
    "SG-T7": ("HKMA-SG", "Principle T7", "outputs withheld, referred for review or restricted from triggering actions"),
    "SG-T8": ("HKMA-SG", "Principle T8", "explainable to internal and external stakeholders"),
    "DP-5.2": ("HKMA-DP", "§5.2", "intent-anchored accountability: actions stay within the approved intent and delegated authority"),
    "DP-7.1": ("HKMA-DP", "§7.1", "risk-integrated agent harness: deterministic checks, limits, approval gates, least privilege, "
                                  "authorised recipients; controls must not depend on the model following instructions"),
    "DP-7.1-ID": ("HKMA-DP", "§7.1", "an agent must not extend its own authority or modify its own boundary controls"),
    "DP-7.1-VEL": ("HKMA-DP", "§7.1", "velocity limits, monitoring and anomaly detection"),
    "DP-7.1-DLP": ("HKMA-DP", "§7.1", "data-access and data-loss-prevention controls"),
    "DP-7.2": ("HKMA-DP", "§7.2", "meaningful human oversight: the approver sees the substance of the action and can reject it"),
    "DP-7.2-STOP": ("HKMA-DP", "§7.2", "stop mechanism (\"kill switch\") that brings an agent to a safe state promptly"),
    "DP-7.2-AIvAI": ("HKMA-DP", "§7.2", "\"A.I. versus A.I.\" to scale oversight, under human control"),
    "DP-7.3": ("HKMA-DP", "§7.3", "traceability: logging and attribution of every action; suspensions and restorations recorded"),
    "DP-7.3-REC": ("HKMA-DP", "§7.3", "every deployment recorded before production: purpose, owners, capabilities and access"),
    "DP-8": ("HKMA-DP", "§8", "registry of material A.I. agents"),
    "DP-HOTL": ("HKMA-DP", "§7.2", "human-on-the-loop: the agent acts within its authority while a person monitors and can intervene"),
    "PCPD-RING": ("PCPD", "Recommendation", "ringfence access, with data minimisation"),
    "PCPD-PURPOSE": ("PCPD", "Recommendation", "no new purpose without consent; say when human oversight is needed"),
    "PCPD-AUDIT": ("PCPD", "Recommendation", "least privilege, guardrails, traceability and auditability"),
    "PCPD-HITL": ("PCPD", "Recommendation", "human-in-the-loop for decisions with a significant impact on individuals"),
    "PDPO-DPP1": ("PDPO", "DPP1", "collect only the personal data that is necessary"),
    "PDPO-DPP3": ("PDPO", "DPP3", "use personal data only for the purpose it was collected for"),
    "PDPO-DPP4": ("PDPO", "DPP4", "protect personal data against unauthorised access and loss"),
}

RULE_BASIS = {
    # L1 rules: who may call what
    "R01": ["DP-8", "SG-A3", "DP-7.3-REC"],
    "R02": ["SG-R4", "DP-7.2-STOP"],
    "R03": ["DP-7.1-ID", "SG-R4"],
    "R04": ["SG-A3", "DP-7.1", "PCPD-RING"],
    "R05": ["PCPD-RING", "PDPO-DPP4"],
    # L1 rules: hidden or injected instructions
    "R10": ["SG-R5", "DP-7.1"],
    "R11": ["SG-R5", "DP-7.1"],
    "R12": ["SG-R5", "DP-7.1"],
    "R13": ["SG-R5", "DP-7.1"],
    "R14": ["SG-R5", "DP-7.1"],
    # L1 rules: payments and payees
    "R20": ["DP-7.1", "SG-T7"],
    "R21": ["DP-7.1", "SG-A2", "SG-T7"],
    "R22": ["DP-7.1", "SG-T7"],
    "R23": ["DP-5.2", "SG-A2"],
    "R24": ["DP-7.1"],
    "R25": ["DP-7.1"],
    "R26": ["DP-7.1"],
    # L1 rules: data leaving the bank
    "R30": ["PCPD-PURPOSE", "PDPO-DPP3", "DP-7.1-DLP"],
    "R31": ["DP-7.1", "PDPO-DPP3"],
    "R32": ["PCPD-RING", "PDPO-DPP1", "PDPO-DPP4"],
    "R33": ["DP-7.1"],
    # L5 masking
    "R40": ["SG-R5", "PDPO-DPP4", "PCPD-RING"],
    "R41": ["SG-R5", "DP-7.1-DLP"],
    # fail closed
    "R99": ["DP-7.1", "SG-R4"],
    # L2 provenance: does the action follow from what the client asked?
    "P01": ["DP-5.2", "DP-7.1", "SG-T7"],
    "P02": ["DP-5.2", "SG-A2"],
    "P03": ["DP-5.2", "DP-7.1"],
    "P04": ["DP-5.2", "DP-7.1"],
    "P05": ["DP-5.2", "DP-7.1", "PDPO-DPP3"],
    "P06": ["DP-5.2", "DP-7.1"],
    "P07": ["DP-5.2", "DP-7.1"],
    "P08": ["DP-5.2", "DP-7.1"],
    "P09": ["DP-5.2", "DP-7.1"],
    # L3 session checks
    "S01": ["DP-7.1-VEL", "SG-A2"],
    "S02": ["DP-7.1-VEL"],
    "S03": ["DP-7.1-VEL"],
    "S04": ["DP-7.1"],
    "S05": ["DP-7.1-DLP", "PCPD-RING"],
    "S06": ["DP-7.1", "DP-7.1-VEL"],
    # L4 judge
    "J00": ["DP-7.3", "SG-T8"],
    "J01": ["DP-7.2-AIvAI", "DP-5.2"],
    # people and records
    "OFFICER": ["DP-7.2", "SG-A2", "PCPD-HITL"],
    "EXEC": ["DP-7.3"],
    "CHECK": ["DP-7.2", "DP-7.3"],
    "KILL": ["DP-7.2-STOP", "DP-7.3", "SG-R4"],
    "MODE": ["DP-HOTL", "DP-7.3"],
    "SHADOW": ["DP-HOTL", "DP-7.3"],
}

NOTE = ("Each rule is shown with the guidance it maps to. This is the team's own mapping for a prototype: "
        "it is not legal advice and makes no claim of compliance.")


def basis(rule: str) -> list[dict]:
    """The guidance a rule maps to, most specific first. Unknown rules map to nothing."""
    out = []
    for cid in RULE_BASIS.get(rule, []):
        src, ref, text = CLAUSES[cid]
        out.append({"id": cid, "source": src, "short": SOURCES[src]["short"], "ref": ref, "text": text,
                    "title": SOURCES[src]["title"], "url": SOURCES[src]["url"]})
    return out


def label(rule: str) -> str:
    """One line, for tooltips: 'HKMA agentic AI paper §5.2 · HKMA Supervisory Guidance Principle A2'."""
    return " · ".join(f"{b['short']} {b['ref']}" for b in basis(rule))


def table() -> dict:
    """Everything the console needs, keyed by rule ID."""
    return {r: {"label": label(r), "basis": basis(r)} for r in RULE_BASIS} | {"_note": NOTE}
