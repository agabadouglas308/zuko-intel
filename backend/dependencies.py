"""
FastAPI dependencies.

get_current_user          — JWT-authenticated user (existing)
require_role              — role-based gate (existing)
get_tenant                — the caller's TenantContext (Phase 12.2b)
require_same_tenant       — raise 403 if the caller is not acting
                            within their own tenant (future use for
                            cross-tenant admin endpoints)
"""
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from backend.routes.auth import get_current_user
from backend.models import User
from src.tenancy.context import TenantContext, default_context


def require_role(required_role: str):
    def role_checker(current_user: User = Depends(get_current_user)):
        if current_user.role != required_role and current_user.role != "admin":
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return current_user
    return role_checker


def get_tenant(request: Request) -> TenantContext:
    """
    Return the TenantContext that TenantMiddleware attached.

    Falls back to the default context if middleware did not run
    (e.g. a route used outside the standard app, or a test calling
    the dependency directly).
    """
    return getattr(request.state, "tenant", default_context())


def require_same_tenant(
    requested_tenant_id: str,
    tenant: TenantContext = Depends(get_tenant),
) -> None:
    """
    Raise 403 if the caller is asking about a tenant they do not
    belong to. Super-admins may override with a special role in a
    future phase.
    """
    if tenant.is_cross_tenant_admin:
        return
    if tenant.tenant_id is None:
        # Anonymous single-tenant installs — nothing to enforce.
        return
    if requested_tenant_id != tenant.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-tenant access denied",
        )
