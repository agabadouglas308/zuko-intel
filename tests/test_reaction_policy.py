import sys, os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pytest
from backend.services.reaction_policy_service import (
    reaction_policy_service,
    ReactionPolicyServiceError,
)


def test_critical_infrastructure_benign():
    r = reaction_policy_service.evaluate("benign", "critical_infrastructure")
    assert r["tier"] == 0
    assert r["tier_name"] == "observe"
    assert r["authority"] == "automatic"


def test_critical_infrastructure_hostile():
    r = reaction_policy_service.evaluate("hostile", "critical_infrastructure")
    assert r["tier"] == 5
    assert r["tier_name"] == "non_kinetic"
    assert r["authority"] == "approver_commander"


def test_conservation_hostile_is_clamped():
    r = reaction_policy_service.evaluate("hostile", "conservation")
    # Policy max is 3, so hostile -> warn only
    assert r["tier"] == 3
    assert r["tier_name"] == "warn"
    assert "max_authorized_tier" in r["prohibitions_hit"]


def test_sar_never_escalates():
    for level in ("benign", "unknown", "suspicious", "hostile"):
        r = reaction_policy_service.evaluate(level, "sar")
        assert r["tier"] <= 1


def test_standing_authorization_applies_to_low_tiers():
    r = reaction_policy_service.evaluate(
        "unknown", "critical_infrastructure",
        context={"standing_authorization_active": True},
    )
    # Tier 1 <= standing max 2
    assert r["standing_authorized"] is True


def test_standing_authorization_rejects_high_tiers():
    r = reaction_policy_service.evaluate(
        "hostile", "critical_infrastructure",
        context={"standing_authorization_active": True},
    )
    # Tier 5 > standing max 2
    assert r["standing_authorized"] is False


def test_unknown_policy_raises():
    with pytest.raises(ReactionPolicyServiceError):
        reaction_policy_service.evaluate("hostile", "not_a_policy")


def test_invalid_threat_level_raises():
    with pytest.raises(ReactionPolicyServiceError):
        reaction_policy_service.evaluate("apocalyptic", "critical_infrastructure")


def test_every_policy_returns_reasons():
    for level in ("benign", "unknown", "suspicious", "hostile"):
        for policy_name in ("critical_infrastructure", "border_security", "conservation", "sar"):
            r = reaction_policy_service.evaluate(level, policy_name)
            assert len(r["reasons"]) >= 1
            assert r["policy_name"]


def test_list_policies_returns_four():
    policies = reaction_policy_service.list_policies()
    assert len(policies) == 4
    keys = [p["key"] for p in policies]
    assert "critical_infrastructure" in keys
    assert "sar" in keys
