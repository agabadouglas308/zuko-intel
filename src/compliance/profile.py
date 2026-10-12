"""
ComplianceProfile — a named set of claims.

A deployment ships with one or more profiles. Each profile represents
a standard or a promise: "data resident in-country", "no external API
dependencies", "audit retained for N years". The verifier runs every
claim and reports a pass/fail summary.
"""
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List

from src.compliance.claim import ComplianceClaim


@dataclass
class ComplianceProfile:
    id: str
    name: str
    description: str
    claims: List[ComplianceClaim] = field(default_factory=list)
    version: str = "1.0"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "claim_count": len(self.claims),
            "claims": [c.to_dict() for c in self.claims],
        }
