"""Shared data types passed between the three modules."""
from __future__ import annotations

from dataclasses import dataclass, field

ENTAILED, REFUTED, NOT_DERIVED, UNKNOWN = "ENTAILED", "REFUTED", "NOT_DERIVED", "UNKNOWN"


@dataclass
class Evidence:
    entity: str
    cls: str
    status: str                      # ENTAILED | REFUTED | NOT_DERIVED | UNKNOWN
    detail: str = ""
    cert: str | None = None          # certificate file name, relative to the project's build/certs (ENTAILED only)
    cert_sha256: str | None = None


@dataclass
class Facts:
    """What the facts module established about one entity. The other modules consume only this."""
    entity: str                      # id used in requests and in Cedar
    iri: str
    entailed: list[str] = field(default_factory=list)   # classes proven by a checked certificate
    refuted: list[str] = field(default_factory=list)    # proven not entailed (checked countermodel, RDFS)
    not_derived: list[str] = field(default_factory=list)  # sound rules derived nothing; NOT a proof of absence
    unknown: list[str] = field(default_factory=list)    # could not be decided (error, timeout, inconsistent)
    evidence: dict[str, Evidence] = field(default_factory=dict)
    values: dict = field(default_factory=dict)          # asserted scalar data (trusted as given, not proven)
    relations: dict = field(default_factory=dict)       # asserted single-valued object links, by target id
    multi_valued: dict = field(default_factory=dict)    # properties with several values: not usable as scalars
    closed_world: bool = True

    sensitive: list[str] = field(default_factory=list)  # classes for which only a proof of absence counts

    def absent(self) -> list[str]:
        """Classes the other modules may treat as 'not a member'.
        Proven absence (REFUTED) always counts. Not-derived counts only under closed_world and only for
        classes not marked sensitive; for sensitive classes missing evidence must never mean absence."""
        if not self.closed_world:
            return list(self.refuted)
        return list(self.refuted) + [c for c in self.not_derived if c not in self.sensitive]

    @property
    def degraded(self) -> bool:
        return bool(self.unknown)

    def view(self) -> dict:
        return {"entity": self.entity, "certified_classes": self.entailed, "refuted": self.refuted,
                "not_derived": self.not_derived, "unknown": self.unknown,
                "treated_as_absent": self.absent(), "values": self.values, "relations": self.relations,
                "multi_valued_ignored": self.multi_valued,
                "certificates": [{"class": c, "sha256": self.evidence[c].cert_sha256, "file": self.evidence[c].cert}
                                 for c in self.entailed if c in self.evidence and self.evidence[c].cert_sha256]}
