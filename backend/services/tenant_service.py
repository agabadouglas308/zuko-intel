"""
TenantService — create, list, and resolve tenants.

On startup, ensures the default tenant exists (idempotent) and assigns
any users without a tenant to it. This is what allows a single-tenant
deployment to keep working when the multi-tenant layer is introduced.
"""
import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import Tenant, User
from src.tenancy.context import DEFAULT_TENANT_CODE, DEFAULT_TENANT_NAME

logger = logging.getLogger("tenant.service")


class TenantServiceError(Exception):
    pass


class TenantService:
    # ------------------------------------------------------------------
    # Query
    # ------------------------------------------------------------------
    def get_by_code(self, db: Session, code: str) -> Optional[Tenant]:
        return db.query(Tenant).filter(Tenant.code == code).first()

    def get_by_id(self, db: Session, tenant_id: str) -> Optional[Tenant]:
        return db.query(Tenant).filter(Tenant.id == tenant_id).first()

    def list_all(self, db: Session) -> List[Tenant]:
        return db.query(Tenant).order_by(Tenant.created_at.asc()).all()

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------
    def create(
        self,
        db: Session,
        code: str,
        display_name: str,
        nation_pack_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Tenant:
        if self.get_by_code(db, code):
            raise TenantServiceError(f"Tenant code '{code}' already exists")
        t = Tenant(
            code=code,
            display_name=display_name,
            nation_pack_id=nation_pack_id,
            tenant_metadata=metadata or {},
        )
        db.add(t)
        db.commit()
        db.refresh(t)
        logger.info("Tenant created: %s (%s)", t.code, t.display_name)
        return t

    # ------------------------------------------------------------------
    # Bootstrap
    # ------------------------------------------------------------------
    def ensure_default(self, db: Session) -> Tenant:
        """
        Ensure the default tenant exists and any users without a tenant
        are assigned to it. Idempotent. Called on startup.
        """
        t = self.get_by_code(db, DEFAULT_TENANT_CODE)
        if t is None:
            t = Tenant(
                code=DEFAULT_TENANT_CODE,
                display_name=DEFAULT_TENANT_NAME,
                nation_pack_id="ug_default",
                tenant_metadata={"bootstrapped": True},
            )
            db.add(t)
            db.commit()
            db.refresh(t)
            logger.info("Default tenant created: %s", t.code)

        # Backfill any users that predate multi-tenancy
        orphaned = (
            db.query(User)
            .filter(User.tenant_id.is_(None))
            .all()
        )
        for u in orphaned:
            u.tenant_id = t.id
        if orphaned:
            db.commit()
            logger.info("Backfilled %d users into tenant '%s'",
                        len(orphaned), t.code)

        return t


tenant_service = TenantService()
