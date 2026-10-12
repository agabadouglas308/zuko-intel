"""
ComplianceClaim — a single declarative statement about a deployment,
paired with a verifier that checks whether it is actually true.

A claim without a verifier is a marketing PDF. This module forces every
claim to be backed by a callable that returns pass/fail plus a
human-readable detail.
"""
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, Optional


@dataclass
class ClaimResult:
    passed: bool
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


VerifierFn = Callable[[], ClaimResult]


@dataclass
class ComplianceClaim:
    id: str
    description: str
    verify: VerifierFn
    category: str = "general"

    def run(self) -> ClaimResult:
        try:
            r = self.verify()
            if not isinstance(r, ClaimResult):
                return ClaimResult(False, f"verifier returned {type(r).__name__}, expected ClaimResult")
            return r
        except Exception as e:
            return ClaimResult(False, f"verifier raised {type(e).__name__}: {e}")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "description": self.description,
            "category": self.category,
            "verifier": getattr(self.verify, "__name__", "anonymous"),
        }
