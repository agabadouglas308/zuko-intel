"""
SSOService — orchestrates the OIDC flow with the DB.

Responsibilities:
    - find the SSOConfig that matches a given email address
    - find or create a User for a verified OIDC subject
    - apply role_mapping (IdP groups -> ZukoIntel roles)

This module is what the auth routes call. The OIDC protocol details
live in src/sso/oidc.py; this file is purely about the business logic
of "who is this person and what tenant do they belong to".
"""
import logging
import re
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import SSOConfig, User, Tenant

logger = logging.getLogger("sso.service")


class SSOServiceError(Exception):
    pass


class SSOService:
    # ------------------------------------------------------------------
    # Discovery of SSO configs
    # ------------------------------------------------------------------
    def list_active_configs(self, db: Session) -> List[SSOConfig]:
        return (
            db.query(SSOConfig)
            .filter(SSOConfig.active == 1)
            .order_by(SSOConfig.display_name)
            .all()
        )

    def find_config_by_domain(
        self, db: Session, email: str,
    ) -> Optional[SSOConfig]:
        """Match an email to an SSO config by its domain suffix."""
        if not email or "@" not in email:
            return None
        domain = email.rsplit("@", 1)[1].lower()
        configs = (
            db.query(SSOConfig)
            .filter(SSOConfig.active == 1)
            .all()
        )
        for c in configs:
            if domain == (c.email_domain or "").lower():
                return c
        return None

    def get_config(self, db: Session, config_id: str) -> Optional[SSOConfig]:
        return db.query(SSOConfig).filter(SSOConfig.id == config_id).first()

    # ------------------------------------------------------------------
    # Provisioning
    # ------------------------------------------------------------------
    def find_or_create_user(
        self,
        db: Session,
        config: SSOConfig,
        claims: Dict[str, Any],
    ) -> User:
        """
        Given verified ID token claims, return the matching local user,
        creating them if the config allows auto-provisioning.

        Matching is by (issuer, subject). If that pair is unknown but
        auto_provision is on, a new user is created in the config's
        tenant with a role derived from role_mapping or default_role.
        """
        issuer = str(claims.get("iss") or config.issuer)
        subject = str(claims.get("sub") or "")
        if not subject:
            raise SSOServiceError("ID token has no 'sub' claim")

        email = str(claims.get("email") or claims.get("preferred_username") or "")
        if not email and not subject:
            raise SSOServiceError("ID token has neither 'email' nor 'sub'")

        # 1. Look for an existing user by (issuer, subject).
        user = (
            db.query(User)
            .filter(
                User.auth_source == "sso",
                User.sso_issuer == issuer,
                User.sso_subject == subject,
            )
            .first()
        )
        if user is not None:
            # Refresh role from mapping on every login (so promotions
            # at the IdP propagate).
            new_role = self._resolve_role(config, claims, existing=user)
            if new_role and new_role != user.role:
                user.role = new_role
                db.commit()
            return user

        # 2. Auto-provision?
        if not config.auto_provision:
            raise SSOServiceError(
                f"User {email or subject} is not provisioned and "
                f"auto-provisioning is disabled for this IdP"
            )

        # 3. Create the user.
        tenant = db.query(Tenant).filter(Tenant.id == config.tenant_id).first()
        if tenant is None:
            raise SSOServiceError(
                f"SSOConfig references tenant {config.tenant_id} that does not exist"
            )

        # Username: prefer email local-part, fall back to subject.
        username = self._derive_username(db, email, subject)
        role = self._resolve_role(config, claims) or config.default_role or "operator"

        # Imported lazily to avoid a circular import: auth.py imports
        # sso_service at module load, and sso_service would otherwise
        # import auth.py at module load too.
        from backend.routes.auth import get_password_hash

        user = User(
            id=self._stable_id(issuer, subject),
            username=username,
            # A random password hash, unreachable: SSO users cannot
            # log in with a password.
            hashed_password=get_password_hash(
                __import__("secrets").token_urlsafe(48)
            ),
            role=role,
            is_active=1,
            tenant_id=tenant.id,
            auth_source="sso",
            sso_subject=subject,
            sso_issuer=issuer,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        logger.info(
            "SSO: provisioned user '%s' (role=%s, tenant=%s)",
            user.username, user.role, tenant.code,
        )
        return user

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _stable_id(issuer: str, subject: str) -> str:
        """Deterministic id so re-provisioning hits the same row."""
        import hashlib
        h = hashlib.sha256(f"{issuer}|{subject}".encode()).hexdigest()
        return f"sso_{h[:24]}"

    def _derive_username(
        self, db: Session, email: str, subject: str,
    ) -> str:
        if email and "@" in email:
            base = email.split("@", 1)[0]
        else:
            base = f"user_{subject[:8]}"
        base = re.sub(r"[^a-zA-Z0-9_.-]", "", base)[:40] or "sso_user"

        # If taken, append a short suffix until unique.
        candidate = base
        i = 1
        while db.query(User).filter(User.username == candidate).first():
            i += 1
            candidate = f"{base}_{i}"
        return candidate

    def _resolve_role(
        self,
        config: SSOConfig,
        claims: Dict[str, Any],
        existing: Optional[User] = None,
    ) -> Optional[str]:
        """
        Determine the ZukoIntel role from IdP groups per role_mapping.
        Returns None if no mapping applies (caller uses default_role
        for new users, keeps existing role for existing users).
        """
        mapping = config.role_mapping or {}
        if not mapping:
            return None

        # Standard group claim names across IdPs:
        #   Azure AD:   "groups" (list of object IDs) or "roles"
        #   Okta:       "groups"
        #   Keycloak:   "groups" (with client-specific claim)
        #   Google:     no groups in ID token by default
        groups = (
            claims.get("groups")
            or claims.get("roles")
            or claims.get("realm_access", {}).get("roles")
            or []
        )
        if isinstance(groups, str):
            groups = [groups]

        # Highest privilege wins: admin > approver > operator.
        priority = {"admin": 3, "approver": 2, "operator": 1}
        best: Optional[str] = None
        best_p = 0
        for g in groups:
            role = mapping.get(g)
            if role and priority.get(role, 0) > best_p:
                best = role
                best_p = priority[role]
        return best


sso_service = SSOService()
