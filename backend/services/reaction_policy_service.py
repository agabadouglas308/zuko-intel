"""
ReactionPolicyService — the Digital Rules of Engagement.

Maps a threat level (from the Understanding layer) to a proposed response
tier and required authority. Does NOT execute anything.

The service is pure and deterministic. All defaults are provided below.
Site operators can override by supplying a custom policy at call time.

Response ladder:
    0  Observe             automatic
    1  Report              automatic
    2  Track / Follow      operator (standing-auth eligible)
    3  Warn / Hail         operator
    4  Contain             approver
    5  Non-kinetic         approver + commander
    6  Kinetic             commander + legal   (disabled by default)
    7  Disengage / RTB     automatic
"""

from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# Tier definitions
# ---------------------------------------------------------------------------

TIERS = {
    0: {"name": "observe",          "action": "observe",   "authority": "automatic"},
    1: {"name": "report",           "action": "report",    "authority": "automatic"},
    2: {"name": "track",            "action": "follow",    "authority": "operator"},
    3: {"name": "warn",             "action": "warn",      "authority": "operator"},
    4: {"name": "contain",          "action": "contain",   "authority": "approver"},
    5: {"name": "non_kinetic",      "action": "intercept_non_kinetic",
        "authority": "approver_commander"},
    6: {"name": "kinetic",          "action": "intercept_kinetic",
        "authority": "commander_legal"},
    7: {"name": "disengage",        "action": "rtl",       "authority": "automatic"},
}

# ---------------------------------------------------------------------------
# Policy templates
# ---------------------------------------------------------------------------

DEFAULT_POLICIES: Dict[str, Dict[str, Any]] = {
    "critical_infrastructure": {
        "name": "Critical Infrastructure",
        "threat_to_tier": {
            "benign": 0,
            "unknown": 1,
            "suspicious": 3,          # track + warn
            "hostile": 5,             # non-kinetic intercept
        },
        "max_authorized_tier": 5,      # never escalate past non-kinetic
        "standing_authorized_up_to": 2, # tier 2 can be pre-authorized
        "immutable_prohibitions": [
            "kinetic_intercept",       # tier 6 never permitted under this policy
        ],
    },

    "border_security": {
        "name": "Border Security",
        "threat_to_tier": {
            "benign": 0,
            "unknown": 2,
            "suspicious": 3,
            "hostile": 5,
        },
        "max_authorized_tier": 5,
        "standing_authorized_up_to": 2,
        "immutable_prohibitions": [
            "kinetic_intercept",
        ],
    },

    "conservation": {
        "name": "Conservation / Anti-Poaching",
        # Policy proposes what would be appropriate in the abstract;
        # max_authorized_tier clamps it to what the site is allowed.
        "threat_to_tier": {
            "benign": 0,
            "unknown": 1,
            "suspicious": 3,
            "hostile": 5,              # abstract proposal; will be clamped to 3
        },
        "max_authorized_tier": 3,      # warn only; never contain under park policy
        "standing_authorized_up_to": 2,
        "immutable_prohibitions": [
            "kinetic_intercept",
            "non_kinetic_intercept",
            "contain",
        ],
    },

    "sar": {
        "name": "Search and Rescue",
        "threat_to_tier": {
            "benign": 0,
            "unknown": 1,
            "suspicious": 1,
            "hostile": 1,              # SAR never escalates against people
        },
        "max_authorized_tier": 1,
        "standing_authorized_up_to": 1,
        "immutable_prohibitions": [
            "kinetic_intercept",
            "non_kinetic_intercept",
            "contain",
            "warn",
        ],
    },
}


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

class ReactionPolicyServiceError(Exception):
    pass


class ReactionPolicyService:
    def evaluate(
        self,
        threat_level: str,
        policy_name: str = "critical_infrastructure",
        context: Optional[Dict[str, Any]] = None,
        custom_policy: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Compute a response proposal for a given threat level.

        Args:
            threat_level: from the Understanding layer
            policy_name:  key in DEFAULT_POLICIES (ignored if custom_policy given)
            context:      optional dict with 'standing_authorization_active' etc.
            custom_policy: full policy dict to override defaults

        Returns:
            {
              "tier": int,
              "tier_name": str,
              "action": str,
              "authority": str,
              "standing_authorized": bool,
              "prohibitions_hit": [str],
              "reasons": [str],
              "policy_name": str,
            }
        """
        ctx = context or {}

        if custom_policy is not None:
            policy = custom_policy
        else:
            policy = None
            try:
                from backend.database import SessionLocal
                from backend.services.policy_service import policy_service
                db = SessionLocal()
                try:
                    policy = policy_service.get_current(db, policy_name)
                finally:
                    db.close()
            except Exception:
                policy = None
            if not policy:
                policy = DEFAULT_POLICIES.get(policy_name)
            if not policy:
                raise ReactionPolicyServiceError(
                    f"Unknown policy '{policy_name}'. "
                    f"Available: {sorted(DEFAULT_POLICIES.keys())}"
                )

        # Validate threat level
        threat_to_tier = policy.get("threat_to_tier", {})
        if threat_level not in threat_to_tier:
            raise ReactionPolicyServiceError(
                f"Policy '{policy['name']}' has no tier for threat level "
                f"'{threat_level}'. Known: {sorted(threat_to_tier.keys())}"
            )

        proposed_tier = int(threat_to_tier[threat_level])
        tier_def = TIERS.get(proposed_tier)
        if not tier_def:
            raise ReactionPolicyServiceError(f"Unknown tier: {proposed_tier}")

        reasons: List[str] = []
        reasons.append(f"Policy '{policy['name']}' maps "
                       f"'{threat_level}' -> tier {proposed_tier} ({tier_def['name']})")

        # ---- Clamp to max authorized tier ----
        max_tier = int(policy.get("max_authorized_tier", 7))
        prohibitions_hit: List[str] = []
        if proposed_tier > max_tier:
            prohibitions_hit.append("max_authorized_tier")
            reasons.append(
                f"Proposed tier {proposed_tier} exceeds policy max {max_tier}; "
                f"clamping"
            )
            proposed_tier = max_tier
            tier_def = TIERS[proposed_tier]

        # ---- Check immutable prohibitions ----
        immutable = set(policy.get("immutable_prohibitions", []))
        if tier_def["action"] in immutable or tier_def["name"] in immutable:
            prohibitions_hit.append(tier_def["name"])
            reasons.append(
                f"Policy forbids '{tier_def['name']}'; downgrading to tier 0 (observe)"
            )
            proposed_tier = 0
            tier_def = TIERS[0]

        # ---- Standing authorization check ----
        standing_max = int(policy.get("standing_authorized_up_to", -1))
        standing_active = bool(ctx.get("standing_authorization_active", False))
        standing_authorized = (
            standing_active
            and proposed_tier <= standing_max
        )
        if standing_authorized:
            reasons.append(
                f"Tier {proposed_tier} <= standing-auth ceiling {standing_max}; "
                f"pre-authorized for this mission"
            )

        return {
            "tier": proposed_tier,
            "tier_name": tier_def["name"],
            "action": tier_def["action"],
            "authority": tier_def["authority"],
            "standing_authorized": standing_authorized,
            "prohibitions_hit": prohibitions_hit,
            "reasons": reasons,
            "policy_name": policy["name"],
        }

    # ------------------------------------------------------------------
    def list_policies(self) -> List[Dict[str, str]]:
        return [
            {"key": k, "name": v["name"], "max_tier": v.get("max_authorized_tier", 7)}
            for k, v in DEFAULT_POLICIES.items()
        ]


reaction_policy_service = ReactionPolicyService()
