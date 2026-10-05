"""
Decision Audit API.

Exposes decision chains to the dashboard and to any forensic tooling.
Every chain is the verifiable reasoning that led to a consequential
action.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Optional

from backend.database import get_db
from backend.models import User
from backend.routes.auth import get_current_user
from backend.services.decision_audit_service import decision_audit_service

router = APIRouter()


@router.get("/decision-audit/chains")
async def list_chains(
    mission_id: Optional[str] = None,
    perception_event_id: Optional[str] = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List decision chains with filters and pagination."""
    return decision_audit_service.list_chains(
        db=db,
        mission_id=mission_id,
        perception_event_id=perception_event_id,
        limit=limit,
        offset=offset,
    )


@router.get("/decision-audit/chains/{decision_id}")
async def get_chain(
    decision_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return the full ordered chain for a decision_id."""
    nodes = decision_audit_service.get_chain(db, decision_id)
    if not nodes:
        raise HTTPException(404, "Decision chain not found")
    return decision_audit_service.chain_to_dict(nodes)
