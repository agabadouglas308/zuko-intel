"""
NationService — install and manage nation packs.

Installing a pack:
    1. For each policy in the pack, upsert a PolicyTemplate.
    2. If the template exists, append a new PolicyVersion (existing
       PolicyService semantics).
    3. If the template is new, create it at version 1.
    4. Record the install in the audit log.

The install is idempotent: re-running a pack with the same content
does NOT create a new version. Only actual changes create versions.
"""
import hashlib
import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import PolicyTemplate, PolicyVersion
from backend.services.policy_service import policy_service, PolicyServiceError
from src.nations import NationPack, list_builtin_packs, load_builtin_pack
from src.governance.audit_logger import AuditLogger

logger = logging.getLogger("nation.service")


class NationServiceError(Exception):
    pass


class NationService:
    # ------------------------------------------------------------------
    # Query built-in packs
    # ------------------------------------------------------------------
    def list_packs(self) -> List[Dict[str, Any]]:
        out = []
        for pack_id in list_builtin_packs():
            p = load_builtin_pack(pack_id)
            out.append({
                "id": p.id,
                "version": p.version,
                "identity": p.identity.__dict__,
                "policy_count": len(p.policies),
            })
        return out

    def get_pack(self, pack_id: str) -> NationPack:
        return load_builtin_pack(pack_id)

    # ------------------------------------------------------------------
    # Install
    # ------------------------------------------------------------------
    def install(self, pack_id: str, db: Session = None) -> Dict[str, Any]:
        """
        Install a nation pack. Idempotent.
        Returns a report of what was created vs. updated.
        """
        pack = load_builtin_pack(pack_id)
        own_session = False
        if db is None:
            db = SessionLocal()
            own_session = True

        created = 0
        updated = 0
        unchanged = 0

        try:
            for policy in pack.policies:
                outcome = self._install_policy(db, policy, pack)
                if outcome == "created":
                    created += 1
                elif outcome == "updated":
                    updated += 1
                else:
                    unchanged += 1

            db.commit()
        finally:
            if own_session:
                db.close()

        AuditLogger.log("NATION_PACK_INSTALLED", {
            "pack_id": pack_id,
            "version": pack.version,
            "policies_created": created,
            "policies_updated": updated,
            "policies_unchanged": unchanged,
        })

        return {
            "pack_id": pack_id,
            "version": pack.version,
            "identity": pack.identity.__dict__,
            "policies_created": created,
            "policies_updated": updated,
            "policies_unchanged": unchanged,
        }

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _install_policy(self, db: Session, policy, pack: NationPack) -> str:
        """Returns 'created' | 'updated' | 'unchanged'."""
        existing = (
            db.query(PolicyTemplate)
            .filter(PolicyTemplate.name == policy.name)
            .first()
        )

        new_hash = self._config_hash(policy.config)

        if existing is None:
            # Create new
            template = PolicyTemplate(
                name=policy.name,
                display_name=policy.display_name,
                description=policy.description,
                active=1,
                current_version=1,
                created_by=f"nation_pack:{pack.id}",
            )
            db.add(template)
            db.flush()
            version = PolicyVersion(
                policy_id=template.id,
                version=1,
                config=policy.config,
                reason=f"Installed from nation pack '{pack.id}' v{pack.version}",
                created_by=f"nation_pack:{pack.id}",
            )
            db.add(version)
            db.flush()
            return "created"

        # Existing — check if content changed
        current = (
            db.query(PolicyVersion)
            .filter(
                PolicyVersion.policy_id == existing.id,
                PolicyVersion.version == existing.current_version,
            )
            .first()
        )
        if current is None:
            # Corrupt state — treat as a version bump
            next_version = existing.current_version + 1
        elif self._config_hash(current.config) == new_hash:
            return "unchanged"
        else:
            next_version = existing.current_version + 1

        version = PolicyVersion(
            policy_id=existing.id,
            version=next_version,
            config=policy.config,
            reason=f"Updated by nation pack '{pack.id}' v{pack.version}",
            created_by=f"nation_pack:{pack.id}",
        )
        db.add(version)
        existing.current_version = next_version
        existing.display_name = policy.display_name
        existing.description = policy.description
        db.flush()
        return "updated"

    @staticmethod
    def _config_hash(config: Dict[str, Any]) -> str:
        """Deterministic hash of a policy config for idempotency checks."""
        canonical = json.dumps(config, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()


nation_service = NationService()
