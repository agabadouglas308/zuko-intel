"""
PolicyService — lifecycle owner of Digital ROE policies.

Policies are first-class data with version history. Every change to a
policy produces a new immutable PolicyVersion. The policy active at the
time of any incident is always recoverable.

The built-in templates from reaction_policy_service are seeded into the
DB on first use. After that, the DB is the source of truth.
"""

import logging
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.models import PolicyTemplate, PolicyVersion
from backend.services.reaction_policy_service import DEFAULT_POLICIES

logger = logging.getLogger("policy.service")


VALID_THREAT_LEVELS = {"benign", "unknown", "suspicious", "hostile"}
VALID_ACTIONS = {
    "observe", "report", "follow", "warn",
    "contain", "non_kinetic_intercept", "kinetic_intercept", "rtl",
}


class PolicyServiceError(Exception):
    pass


class PolicyService:
    def __init__(self):
        pass

    # ------------------------------------------------------------------
    # Seeding
    # ------------------------------------------------------------------
    def seed_from_defaults(self, db: Session) -> int:
        """
        Idempotently seed the four built-in policies from
        reaction_policy_service.DEFAULT_POLICIES into the DB.

        Returns the number of policies created.
        """
        created = 0
        for name, config in DEFAULT_POLICIES.items():
            existing = (
                db.query(PolicyTemplate)
                .filter(PolicyTemplate.name == name)
                .first()
            )
            if existing:
                continue
            self._create_unsafe(
                db=db,
                name=name,
                display_name=config.get("name", name),
                description=f"Built-in template: {name}",
                config=config,
                created_by="system",
                reason="Initial seed from built-in defaults",
            )
            created += 1

        if created:
            logger.info("Seeded %d built-in policies", created)
        return created

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------
    def create_policy(
        self,
        db: Session,
        name: str,
        display_name: str,
        config: Dict[str, Any],
        description: Optional[str] = None,
        created_by: Optional[str] = None,
    ) -> PolicyTemplate:
        """Create a new policy with version 1. Fails if name exists."""
        if not name or len(name) > 64:
            raise PolicyServiceError("Policy name must be 1-64 characters")
        existing = db.query(PolicyTemplate).filter(PolicyTemplate.name == name).first()
        if existing:
            raise PolicyServiceError(f"Policy '{name}' already exists")

        self._validate_config(config)

        return self._create_unsafe(
            db=db,
            name=name,
            display_name=display_name,
            description=description,
            config=config,
            created_by=created_by or "system",
            reason="Initial version",
        )

    def _create_unsafe(
        self,
        db: Session,
        name: str,
        display_name: str,
        description: Optional[str],
        config: Dict[str, Any],
        created_by: str,
        reason: str,
    ) -> PolicyTemplate:
        template = PolicyTemplate(
            id=str(uuid.uuid4()),
            name=name,
            display_name=display_name,
            description=description,
            active=1,
            current_version=1,
            created_by=created_by,
        )
        db.add(template)
        db.flush()

        version = PolicyVersion(
            id=str(uuid.uuid4()),
            policy_id=template.id,
            version=1,
            config=config,
            reason=reason,
            created_by=created_by,
        )
        db.add(version)
        db.commit()
        db.refresh(template)
        return template

    # ------------------------------------------------------------------
    # Update (creates a new version)
    # ------------------------------------------------------------------
    def update_policy(
        self,
        db: Session,
        name: str,
        config: Dict[str, Any],
        reason: str,
        created_by: Optional[str] = None,
    ) -> PolicyTemplate:
        """Create a new version of an existing policy."""
        template = db.query(PolicyTemplate).filter(PolicyTemplate.name == name).first()
        if not template:
            raise PolicyServiceError(f"Policy '{name}' not found")
        if not reason or not reason.strip():
            raise PolicyServiceError("A reason is required for a policy change")

        self._validate_config(config)

        new_version_number = template.current_version + 1
        version = PolicyVersion(
            id=str(uuid.uuid4()),
            policy_id=template.id,
            version=new_version_number,
            config=config,
            reason=reason,
            created_by=created_by or "system",
        )
        db.add(version)
        template.current_version = new_version_number
        db.commit()
        db.refresh(template)

        logger.info("Policy %s updated to version %d", name, new_version_number)
        return template

    # ------------------------------------------------------------------
    # Activation
    # ------------------------------------------------------------------
    def activate(self, db: Session, name: str) -> PolicyTemplate:
        template = self._get_template(db, name)
        template.active = 1
        db.commit()
        db.refresh(template)
        return template

    def deactivate(self, db: Session, name: str) -> PolicyTemplate:
        template = self._get_template(db, name)
        template.active = 0
        db.commit()
        db.refresh(template)
        return template

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------
    def get_current(self, db: Session, name: str) -> Optional[Dict[str, Any]]:
        """
        Return the config of the current version of a policy.
        Falls back to the built-in default if the policy is not in the DB
        (backward compatibility).
        """
        template = db.query(PolicyTemplate).filter(PolicyTemplate.name == name).first()
        if not template:
            return DEFAULT_POLICIES.get(name)

        version = (
            db.query(PolicyVersion)
            .filter(
                PolicyVersion.policy_id == template.id,
                PolicyVersion.version == template.current_version,
            )
            .first()
        )
        return version.config if version else DEFAULT_POLICIES.get(name)

    def get_version(
        self, db: Session, name: str, version: int
    ) -> Optional[Dict[str, Any]]:
        """Return a specific version. Used for forensic queries."""
        template = db.query(PolicyTemplate).filter(PolicyTemplate.name == name).first()
        if not template:
            return None
        row = (
            db.query(PolicyVersion)
            .filter(
                PolicyVersion.policy_id == template.id,
                PolicyVersion.version == version,
            )
            .first()
        )
        return row.config if row else None

    def list_policies(self, db: Session, active_only: bool = False) -> List[Dict[str, Any]]:
        q = db.query(PolicyTemplate)
        if active_only:
            q = q.filter(PolicyTemplate.active == 1)
        rows = q.order_by(PolicyTemplate.name).all()

        result = []
        for t in rows:
            current = (
                db.query(PolicyVersion)
                .filter(
                    PolicyVersion.policy_id == t.id,
                    PolicyVersion.version == t.current_version,
                )
                .first()
            )
            result.append({
                "id": t.id,
                "name": t.name,
                "display_name": t.display_name,
                "description": t.description,
                "active": bool(t.active),
                "current_version": t.current_version,
                "created_by": t.created_by,
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "updated_at": t.updated_at.isoformat() if t.updated_at else None,
                "config": current.config if current else None,
            })
        return result

    def list_versions(self, db: Session, name: str) -> List[Dict[str, Any]]:
        template = self._get_template(db, name)
        rows = (
            db.query(PolicyVersion)
            .filter(PolicyVersion.policy_id == template.id)
            .order_by(PolicyVersion.version.desc())
            .all()
        )
        return [
            {
                "version": v.version,
                "config": v.config,
                "reason": v.reason,
                "created_by": v.created_by,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
            for v in rows
        ]

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------
    def _validate_config(self, config: Dict[str, Any]) -> None:
        if not isinstance(config, dict):
            raise PolicyServiceError("Config must be a dict")
        if "threat_to_tier" not in config:
            raise PolicyServiceError("Config must contain 'threat_to_tier'")

        mapping = config["threat_to_tier"]
        if not isinstance(mapping, dict):
            raise PolicyServiceError("threat_to_tier must be a dict")

        for level, tier in mapping.items():
            if level not in VALID_THREAT_LEVELS:
                raise PolicyServiceError(f"Unknown threat level: {level}")
            if not isinstance(tier, int) or tier < 0 or tier > 7:
                raise PolicyServiceError(f"Tier for {level} must be 0-7, got {tier}")

        max_tier = config.get("max_authorized_tier", 7)
        if not isinstance(max_tier, int) or max_tier < 0 or max_tier > 7:
            raise PolicyServiceError(f"max_authorized_tier must be 0-7, got {max_tier}")

        for action in config.get("immutable_prohibitions", []):
            if action not in VALID_ACTIONS:
                raise PolicyServiceError(f"Unknown prohibited action: {action}")

    # ------------------------------------------------------------------
    def _get_template(self, db: Session, name: str) -> PolicyTemplate:
        t = db.query(PolicyTemplate).filter(PolicyTemplate.name == name).first()
        if not t:
            raise PolicyServiceError(f"Policy '{name}' not found")
        return t


policy_service = PolicyService()
