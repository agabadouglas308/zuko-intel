"""
Tenant context — the source of truth for "which tenant is this request
operating under?"

Three inputs feed this:
    1. The JWT claim (post-login) — the authoritative source.
    2. The default tenant (env DEFAULT_TENANT_CODE) — used for
       bootstrap and for requests without a tenant claim.
    3. Explicit override (rarely) — an admin acting across tenants.

The context object is passed around as an immutable value. It is not
stored on the session; the middleware attaches it to request.state and
FastAPI dependencies surface it to handlers.
"""
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class TenantContext:
    tenant_id: Optional[str]
    tenant_code: Optional[str]
    is_default: bool = False
    is_cross_tenant_admin: bool = False

    def is_anonymous(self) -> bool:
        return self.tenant_id is None and self.tenant_code is None


# The default tenant code used when nothing else is present. This is
# how a single-tenant deployment keeps working without per-user
# tenant assignments.
DEFAULT_TENANT_CODE = "ug"
DEFAULT_TENANT_NAME = "Uganda"


def context_from_claims(claims: dict) -> TenantContext:
    """Build a TenantContext from a JWT claim dict."""
    tid = claims.get("tenant_id")
    tcode = claims.get("tenant")
    if tid is None and tcode is None:
        # Fall back to the default tenant so single-tenant installs
        # never see a "no tenant" state.
        return TenantContext(
            tenant_id=None,
            tenant_code=DEFAULT_TENANT_CODE,
            is_default=True,
        )
    return TenantContext(
        tenant_id=str(tid) if tid else None,
        tenant_code=str(tcode) if tcode else None,
        is_default=False,
    )


def default_context() -> TenantContext:
    return TenantContext(
        tenant_id=None,
        tenant_code=DEFAULT_TENANT_CODE,
        is_default=True,
    )
