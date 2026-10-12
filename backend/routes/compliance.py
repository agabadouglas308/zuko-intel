"""
Compliance API — expose the profiles and their live verification state.

Endpoints:
  GET /compliance/profiles              list all profiles + pass/fail
  GET /compliance/profiles/{id}         one profile with claim detail
  GET /compliance/summary               roll-up across all profiles
"""
from fastapi import APIRouter, Depends, HTTPException

from backend.models import User
from backend.routes.auth import get_current_user
from src.compliance import verifier, ALL_PROFILES

router = APIRouter()


@router.get("/compliance/profiles")
async def list_profiles(current_user: User = Depends(get_current_user)):
    result = verifier.verify_all()
    return result


@router.get("/compliance/profiles/{profile_id}")
async def get_profile_result(
    profile_id: str,
    current_user: User = Depends(get_current_user),
):
    try:
        return verifier.verify_profile(profile_id)
    except KeyError:
        raise HTTPException(404, f"Unknown profile '{profile_id}'")


@router.get("/compliance/summary")
async def summary(current_user: User = Depends(get_current_user)):
    result = verifier.verify_all()
    s = result["summary"]
    # overall status: compliant iff every claim in every profile passed
    return {
        "compliant": s["failed_claims"] == 0,
        "profiles": s["profiles"],
        "total_claims": s["total_claims"],
        "passed_claims": s["passed_claims"],
        "failed_claims": s["failed_claims"],
    }


@router.get("/compliance/available")
async def available_profiles(current_user: User = Depends(get_current_user)):
    """Return the static definitions of every profile (no verification)."""
    return {"profiles": [p.to_dict() for p in ALL_PROFILES]}
