"""
Policy API — CRUD + versioning for Digital ROE policies.

Endpoints:
  GET    /policy/list                  list all policies (with config)
  GET    /policy/{name}                get current config
  GET    /policy/{name}/versions       full version history
  GET    /policy/{name}/versions/{v}   one specific version (forensic)
  POST   /policy                       create a new policy
  PUT    /policy/{name}                create a new version
  POST   /policy/{name}/activate       enable
  POST   /policy/{name}/deactivate     disable
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from typing import Any, Dict, Optional

from backend.database import get_db
from backend.models import User
from backend.routes.auth import get_current_user
from backend.dependencies import require_role
from backend.services.policy_service import policy_service, PolicyServiceError

router = APIRouter()


class PolicyCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=64,
                      pattern="^[a-z0-9_]+$")
    display_name: str = Field(..., min_length=1, max_length=128)
    description: Optional[str] = None
    config: Dict[str, Any]


class PolicyUpdateRequest(BaseModel):
    config: Dict[str, Any]
    reason: str = Field(..., min_length=3, max_length=500)


# ---------------------------------------------------------------------------
# Read endpoints (any authenticated user)
# ---------------------------------------------------------------------------

@router.get("/policy/list")
async def list_policies(
    active_only: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"policies": policy_service.list_policies(db, active_only=active_only)}


@router.get("/policy/{name}")
async def get_policy(
    name: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        config = policy_service.get_current(db, name)
    except PolicyServiceError as e:
        raise HTTPException(404, str(e))
    if config is None:
        raise HTTPException(404, f"Policy '{name}' not found")
    return {"name": name, "config": config}


@router.get("/policy/{name}/versions")
async def list_versions(
    name: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        versions = policy_service.list_versions(db, name)
    except PolicyServiceError as e:
        raise HTTPException(404, str(e))
    return {"name": name, "versions": versions}


@router.get("/policy/{name}/versions/{version}")
async def get_version(
    name: str,
    version: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    config = policy_service.get_version(db, name, version)
    if config is None:
        raise HTTPException(404, f"Version {version} of '{name}' not found")
    return {"name": name, "version": version, "config": config}


# ---------------------------------------------------------------------------
# Write endpoints (admin or approver only)
# ---------------------------------------------------------------------------

@router.post("/policy")
async def create_policy(
    body: PolicyCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("admin")),
):
    try:
        template = policy_service.create_policy(
            db=db,
            name=body.name,
            display_name=body.display_name,
            description=body.description,
            config=body.config,
            created_by=current_user.username,
        )
    except PolicyServiceError as e:
        raise HTTPException(400, str(e))
    return {
        "name": template.name,
        "display_name": template.display_name,
        "current_version": template.current_version,
    }


@router.put("/policy/{name}")
async def update_policy(
    name: str,
    body: PolicyUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("admin")),
):
    try:
        template = policy_service.update_policy(
            db=db,
            name=name,
            config=body.config,
            reason=body.reason,
            created_by=current_user.username,
        )
    except PolicyServiceError as e:
        raise HTTPException(400, str(e))
    return {
        "name": template.name,
        "current_version": template.current_version,
    }


@router.post("/policy/{name}/activate")
async def activate_policy(
    name: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("admin")),
):
    try:
        template = policy_service.activate(db, name)
    except PolicyServiceError as e:
        raise HTTPException(404, str(e))
    return {"name": template.name, "active": True}


@router.post("/policy/{name}/deactivate")
async def deactivate_policy(
    name: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("admin")),
):
    try:
        template = policy_service.deactivate(db, name)
    except PolicyServiceError as e:
        raise HTTPException(404, str(e))
    return {"name": template.name, "active": False}
