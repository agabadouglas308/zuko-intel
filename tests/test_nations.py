"""Phase 12.1 — nation policy packs."""
import pytest

from src.nations import (
    NationPack,
    NationPolicy,
    NationIdentity,
    list_builtin_packs,
    load_builtin_pack,
)
from backend.services.nation_service import nation_service


# ---------------------------------------------------------------------------
# Pack model
# ---------------------------------------------------------------------------

def test_ug_pack_is_builtin():
    assert "ug_default" in list_builtin_packs()


def test_load_ug_pack():
    p = load_builtin_pack("ug_default")
    assert p.identity.code == "ug"
    assert p.identity.display_name == "Uganda"
    assert p.identity.regulator is not None
    assert len(p.policies) == 4


def test_ug_pack_policy_names():
    p = load_builtin_pack("ug_default")
    names = {pol.name for pol in p.policies}
    assert names == {"critical_infrastructure", "border_security",
                     "conservation", "sar"}


def test_ug_pack_prohibitions_intact():
    p = load_builtin_pack("ug_default")
    sar = next(pol for pol in p.policies if pol.name == "sar")
    # SAR must never escalate against people.
    assert "kinetic_intercept" in sar.config["immutable_prohibitions"]
    assert sar.config["max_authorized_tier"] == 1


def test_unknown_pack_raises():
    with pytest.raises(KeyError):
        load_builtin_pack("does_not_exist")


def test_pack_roundtrip_dict():
    p = load_builtin_pack("ug_default")
    d = p.to_dict()
    p2 = NationPack.from_dict(d)
    assert p2.id == p.id
    assert p2.identity.code == p.identity.code
    assert len(p2.policies) == len(p.policies)


def test_custom_pack_constructible():
    p = NationPack(
        id="test_pack",
        identity=NationIdentity(code="xx", display_name="Test Land"),
        policies=[
            NationPolicy(
                name="test_policy",
                display_name="Test",
                description="Test policy",
                config={
                    "name": "Test",
                    "threat_to_tier": {"benign": 0, "unknown": 1,
                                        "suspicious": 2, "hostile": 3},
                    "max_authorized_tier": 3,
                    "standing_authorized_up_to": 1,
                    "immutable_prohibitions": [],
                },
            ),
        ],
    )
    assert p.identity.code == "xx"
    assert len(p.policies) == 1


# ---------------------------------------------------------------------------
# Installer service
# ---------------------------------------------------------------------------

def test_install_creates_policies():
    """
    Installing the Uganda pack should create all four policies in the
    test DB. Idempotent on second run.
    """
    from backend.database import SessionLocal
    from backend.models import PolicyTemplate

    db = SessionLocal()
    try:
        # First install: any mix of created / updated / unchanged is fine,
        # but the total must be the pack's policy count. The Uganda pack
        # legitimately differs from the seeded defaults (e.g. conservation
        # is named "Conservation" in the pack vs "Conservation / Anti-Poaching"
        # in the reaction_policy_service seed), so `updated` can be non-zero.
        result1 = nation_service.install("ug_default", db=db)
        assert result1["pack_id"] == "ug_default"
        total1 = (result1["policies_created"]
                  + result1["policies_updated"]
                  + result1["policies_unchanged"])
        assert total1 == 4

        # Second install: everything is now in sync with the pack → no-op.
        result2 = nation_service.install("ug_default", db=db)
        assert result2["policies_updated"] == 0
        assert result2["policies_created"] == 0
        assert result2["policies_unchanged"] == 4

        # Confirm the templates exist
        for name in ("critical_infrastructure", "border_security",
                     "conservation", "sar"):
            t = db.query(PolicyTemplate).filter(PolicyTemplate.name == name).first()
            assert t is not None, f"missing {name}"
    finally:
        db.close()


def test_install_unknown_pack_raises():
    with pytest.raises(KeyError):
        nation_service.install("does_not_exist")
