"""Service principals.

The mission engine needs an identity for its internal vehicle calls. That
identity must exist in the database, or every dispatched command fails
with 401. Historically it was created by hand, which meant a fresh
install could plan and approve a mission but never execute one.

ensure_system_principal() makes it deterministic: it is called from the
app lifespan and again from MCEService.start_mission(), so both a normal
boot and an in-process test client get the same guarantee.
"""
import secrets
import uuid

from sqlalchemy.orm import Session

SYSTEM_MCE_USERNAME = "system_mce"


def ensure_system_principal(db: Session):
    """Create the MCE service account if it is missing. Idempotent."""
    from backend.models import User
    from backend.routes.auth import get_password_hash

    user = db.query(User).filter(User.username == SYSTEM_MCE_USERNAME).first()
    if user is not None:
        # Repair a half-provisioned account rather than failing later.
        changed = False
        if user.role != "admin":
            user.role = "admin"
            changed = True
        if not user.is_active:
            user.is_active = 1
            changed = True
        if changed:
            db.commit()
        return user

    tenant_id = None
    try:
        from backend.services.tenant_service import tenant_service
        tenant = tenant_service.ensure_default(db)
        tenant_id = tenant.id if tenant else None
    except Exception:
        db.rollback()

    user = User(
        id=str(uuid.uuid4()),
        username=SYSTEM_MCE_USERNAME,
        # Unusable interactive password: the account is only ever used
        # through a signed token minted by the mission engine.
        hashed_password=get_password_hash(secrets.token_urlsafe(48)),
        role="admin",
        is_active=1,
        tenant_id=tenant_id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user
