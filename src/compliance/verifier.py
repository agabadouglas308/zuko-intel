"""
ComplianceVerifier — runs every claim in every profile, produces a
result report.

Result shape per profile:
    {
      "profile_id": str,
      "name": str,
      "description": str,
      "version": str,
      "total": int,
      "passed": int,
      "failed": int,
      "compliant": bool,
      "claims": [{id, description, category, passed, detail}, ...]
    }
"""
from typing import Any, Dict, List, Optional

from src.compliance.profile import ComplianceProfile
from src.compliance.profiles import ALL_PROFILES, get_profile


class ComplianceVerifier:
    def __init__(self, profiles: Optional[List[ComplianceProfile]] = None):
        self._profiles = profiles if profiles is not None else ALL_PROFILES

    def verify_profile(self, profile_id: str) -> Dict[str, Any]:
        p = get_profile(profile_id)
        results = []
        passed = 0
        for c in p.claims:
            r = c.run()
            if r.passed:
                passed += 1
            results.append({
                "id": c.id,
                "description": c.description,
                "category": c.category,
                "passed": r.passed,
                "detail": r.detail,
            })
        total = len(results)
        return {
            "profile_id": p.id,
            "name": p.name,
            "description": p.description,
            "version": p.version,
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "compliant": passed == total,
            "claims": results,
        }

    def verify_all(self) -> Dict[str, Any]:
        profiles = [self.verify_profile(p.id) for p in self._profiles]
        totals = {
            "profiles": len(profiles),
            "compliant": sum(1 for p in profiles if p["compliant"]),
            "total_claims": sum(p["total"] for p in profiles),
            "passed_claims": sum(p["passed"] for p in profiles),
            "failed_claims": sum(p["failed"] for p in profiles),
        }
        return {"summary": totals, "profiles": profiles}


verifier = ComplianceVerifier()
