"""
Reaction Policy API.

Exposes the Digital ROE service for inspection and dry-run evaluation.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Dict, Any, Optional

from backend.models import User
from backend.routes.auth import get_current_user
from backend.services.reaction_policy_service import (
    reaction_policy_service,
    ReactionPolicyServiceError,
)

router = APIRouter()


class PolicyEvalRequest(BaseModel):
    threat_level: str = Field(..., pattern="^(benign|unknown|suspicious|hostile)$")
    policy_name: str = "critical_infrastructure"
    context: Optional[Dict[str, Any]] = None


@router.get("/reaction-policy/list")
async def list_policies(current_user: User = Depends(get_current_user)):
    return {"policies": reaction_policy_service.list_policies()}


@router.post("/reaction-policy/evaluate")
async def evaluate_policy(
    req: PolicyEvalRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        return reaction_policy_service.evaluate(
            threat_level=req.threat_level,
            policy_name=req.policy_name,
            context=req.context,
        )
    except ReactionPolicyServiceError as e:
        raise HTTPException(400, str(e))
