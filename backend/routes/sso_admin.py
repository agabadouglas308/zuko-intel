"""
Admin API for SSO configurations.

Ministry IT creates one SSOConfig per IdP integration. There is no
write path from staff; only admins manage these.
"""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from typing import Dict, List, Optional

from backend.database import get_db
from backend.models import User, SSOConfig, Tenant
from backend.services.crypto import get_cipher, CipherError
from backend.dependencies import require_role
from backend.routes.auth import get_current_user

router = APIRouter()


class SSOConfigCreate(BaseModel):
    tenant_id: str = Field(..., min_length=1)
    display_name: str = Field(..., min_length=1, max_length=128)
    issuer: str = Field(..., min_length=8, max_length=255)
    client_id: str = Field(..., min_length=1, max_length=255)
    client_secret: str = Field(..., min_length=1, max_length=255)
    redirect_uri: str = Field(..., min_length=8, max_length=255)
    email_domain: str = Field(..., min_length=3, max_length=128)
    default_role: str = Field("operator", pattern="^(admin|approver|operator)$")
    role_mapping: Optional[Dict[str, str]] = None
    auto_provision: bool = True


class SSOConfigOut(BaseModel):
    id: str
    tenant_id: str
    display_name: str
    issuer: str
    email_domain: str
    default_role: str
    auto_provision: bool
    active: bool


def _to_out(c: SSOConfig) -> SSOConfigOut:
    return SSOConfigOut(
        id=c.id,
        tenant_id=c.tenant_id,
        display_name=c.display_name,
        issuer=c.issuer,
        email_domain=c.email_domain,
        default_role=c.default_role,
        auto_provision=bool(c.auto_provision),
        active=bool(c.active),
    )


@router.get("/admin/sso/configs", response_model=List[SSOConfigOut])
def list_configs(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("admin")),
):
    return [_to_out(c) for c in db.query(SSOConfig).order_by(SSOConfig.display_name).all()]


@router.post("/admin/sso/configs", response_model=SSOConfigOut)
def create_config(
    body: SSOConfigCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("admin")),
):
    if not db.query(Tenant).filter(Tenant.id == body.tenant_id).first():
        raise HTTPException(404, "Tenant not found")
    if db.query(SSOConfig).filter(SSOConfig.issuer == body.issuer).first():
        raise HTTPException(400, "An SSO config for this issuer already exists")
    if db.query(SSOConfig).filter(SSOConfig.email_domain == body.email_domain).first():
        raise HTTPException(400, "An SSO config for this email domain already exists")

    try:
        enc_secret = get_cipher().encrypt(body.client_secret)
    except CipherError as e:
        raise HTTPException(500, f"Secret encryption unavailable: {e}")

    c = SSOConfig(
        id=str(uuid.uuid4()),
        tenant_id=body.tenant_id,
        display_name=body.display_name,
        issuer=body.issuer,
        client_id=body.client_id,
        client_secret=enc_secret,
        redirect_uri=body.redirect_uri,
        email_domain=body.email_domain,
        default_role=body.default_role,
        role_mapping=body.role_mapping or {},
        auto_provision=1 if body.auto_provision else 0,
        active=1,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return _to_out(c)


@router.delete("/admin/sso/configs/{config_id}")
def deactivate_config(
    config_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("admin")),
):
    c = db.query(SSOConfig).filter(SSOConfig.id == config_id).first()
    if not c:
        raise HTTPException(404, "SSO config not found")
    c.active = 0
    db.commit()
    return {"ok": True, "active": False}
