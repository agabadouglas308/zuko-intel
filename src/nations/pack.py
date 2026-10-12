"""
NationPack — a declarative policy set for one sovereign deployment.

A pack bundles:
    - the nation's identity (code, display name, timezone, language)
    - the Digital Rules of Engagement (one or more named policies)
    - optional mission policy overrides (risk thresholds, approval roles)

A pack is pure data. It can be loaded from JSON on disk, or created
programmatically in tests. It is installed into the DB by the
NationService, which upserts each policy as a versioned
PolicyTemplate + PolicyVersion.

Design principle: a nation's rules of engagement are its own. They
must be reviewable by its own legal officers, versionable, and
auditable. The pack format makes all three true.
"""
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class NationIdentity:
    code: str                # ISO 3166-1 alpha-2 (lowercase): "ug", "ke", "rw"
    display_name: str        # "Uganda"
    timezone: str = "UTC"
    default_language: str = "en"
    regulator: Optional[str] = None      # "Ministry of Defence and Veteran Affairs"
    notes: Optional[str] = None


@dataclass
class NationPolicy:
    """One policy entry inside a nation pack."""
    name: str                # unique key, e.g. "critical_infrastructure"
    display_name: str
    description: str
    config: Dict[str, Any]   # same shape as PolicyTemplate.config


@dataclass
class NationPack:
    id: str                  # "ug_default", "ke_default"
    identity: NationIdentity
    policies: List[NationPolicy] = field(default_factory=list)
    # Optional mission-level overrides (risk thresholds, approver roles)
    mission_policy_overrides: Dict[str, Any] = field(default_factory=dict)
    version: str = "1.0"

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "identity": asdict(self.identity),
            "policies": [
                {
                    "name": p.name,
                    "display_name": p.display_name,
                    "description": p.description,
                    "config": p.config,
                }
                for p in self.policies
            ],
            "mission_policy_overrides": self.mission_policy_overrides,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "NationPack":
        identity = NationIdentity(**data["identity"])
        policies = [
            NationPolicy(
                name=p["name"],
                display_name=p["display_name"],
                description=p.get("description", ""),
                config=p["config"],
            )
            for p in data.get("policies", [])
        ]
        return cls(
            id=data["id"],
            identity=identity,
            policies=policies,
            mission_policy_overrides=data.get("mission_policy_overrides", {}),
            version=data.get("version", "1.0"),
        )

    @classmethod
    def from_file(cls, path: str) -> "NationPack":
        return cls.from_dict(json.loads(Path(path).read_text()))


# ---------------------------------------------------------------------------
# Pack discovery
# ---------------------------------------------------------------------------

PACKS_DIR = Path(__file__).parent / "packs"


def list_builtin_packs() -> List[str]:
    return sorted(p.stem for p in PACKS_DIR.glob("*.json"))


def load_builtin_pack(pack_id: str) -> NationPack:
    path = PACKS_DIR / f"{pack_id}.json"
    if not path.exists():
        raise KeyError(
            f"Unknown nation pack '{pack_id}'. "
            f"Available: {list_builtin_packs()}"
        )
    return NationPack.from_file(str(path))
