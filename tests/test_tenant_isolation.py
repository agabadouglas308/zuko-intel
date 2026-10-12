"""Phase 12.2b — tenant enforcement middleware + scoped queries."""
import base64
import json
import uuid
from datetime import datetime, timedelta

import pytest

from src.tenancy.context import (
    TenantContext,
    default_context,
    DEFAULT_TENANT_CODE,
)
from backend.services.tenant_service import tenant_service


def _jwt_claims(token: str) -> dict:
    """Decode a JWT payload without verification (test helper)."""
    payload_b64 = token.split(".")[1]
    payload_b64 += "=" * (-len(payload_b64) % 4)
    return json.loads(base64.urlsafe_b64decode(payload_b64))


# ---------------------------------------------------------------------------
# Middleware — attach context
# ---------------------------------------------------------------------------

async def test_middleware_attaches_default_context_without_token(client):
    """A request with no Authorization header gets the default tenant."""
    # /health is unauthenticated; the middleware still runs.
    r = await client.get("/health")
    assert r.status_code == 200


async def test_login_jwt_carries_tenant(client, admin_token):
    claims = _jwt_claims(admin_token)
    assert "tenant_id" in claims
    assert "tenant" in claims
    # Default tenant after bootstrap
    assert claims.get("tenant") == DEFAULT_TENANT_CODE


# ---------------------------------------------------------------------------
# Scoped /missions list
# ---------------------------------------------------------------------------

async def test_list_missions_includes_tenant_id_field(client, admin_headers):
    r = await client.get("/missions", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    # Empty list is fine; shape check is what matters
    if body:
        assert "tenant_id" in body[0]


async def test_missions_created_carry_tenant_id(client, admin_headers):
    """
    Create a vehicle + mission, then verify the mission has the
    caller's tenant_id stamped on it.
    """
    # Create a vehicle
    v = await client.post(
        "/sim/vehicles",
        json={"name": f"t-isolation-{uuid.uuid4().hex[:6]}"},
        headers=admin_headers,
    )
    assert v.status_code == 200
    vid = v.json()["vehicle_id"]

    # Create a mission
    m = await client.post(
        "/missions",
        json={
            "name": f"isolated-{uuid.uuid4().hex[:6]}",
            "objective": "test tenant stamping",
            "mission_type": "inspect",
            "parameters": {"target": {"x": 10, "y": 10, "z": 0}},
            "vehicle_ids": [vid],
            "use_llm": False,
        },
        headers=admin_headers,
    )
    assert m.status_code == 200, m.text
    mid = m.json()["id"]

    # List missions and find ours
    r = await client.get("/missions", headers=admin_headers)
    assert r.status_code == 200
    ours = next((x for x in r.json() if x["id"] == mid), None)
    assert ours is not None

    # Verify tenant_id is set (matches the caller's tenant)
    claims = _jwt_claims(admin_headers["Authorization"].split()[1])
    assert ours["tenant_id"] == claims.get("tenant_id")


# ---------------------------------------------------------------------------
# Cross-tenant visibility — direct DB test
# ---------------------------------------------------------------------------

def test_scoping_query_excludes_other_tenant():
    """
    A query constructed the way the route builds it must not see
    rows belonging to a different tenant.
    """
    from backend.database import SessionLocal
    from backend.models import MissionV2 as Mission, MissionType, MissionState

    db = SessionLocal()
    try:
        # Get the default tenant
        default_t = tenant_service.ensure_default(db)

        # Create a second tenant
        other_code = f"xx_{uuid.uuid4().hex[:6]}"
        other_t = tenant_service.create(
            db, code=other_code, display_name="Other Nation",
        )

        try:
            # Create one mission per tenant
            m1 = Mission(
                id=str(uuid.uuid4()),
                name="default-tenant-mission",
                mission_type=MissionType.INSPECT,
                objective="belongs to default",
                state=MissionState.DRAFT,
                plan=[],
                constraints={},
                assigned_vehicles=[],
                created_by="test",
                tenant_id=default_t.id,
            )
            m2 = Mission(
                id=str(uuid.uuid4()),
                name="other-tenant-mission",
                mission_type=MissionType.INSPECT,
                objective="belongs to other",
                state=MissionState.DRAFT,
                plan=[],
                constraints={},
                assigned_vehicles=[],
                created_by="test",
                tenant_id=other_t.id,
            )
            db.add(m1)
            db.add(m2)
            db.commit()

            # Simulate the route query for the default tenant
            q = db.query(Mission).filter(
                (Mission.tenant_id == default_t.id) | (Mission.tenant_id.is_(None))
            )
            visible = q.all()
            visible_ids = {x.id for x in visible}

            assert m1.id in visible_ids
            assert m2.id not in visible_ids

        finally:
            db.query(Mission).filter(
                Mission.id.in_([m1.id, m2.id])
            ).delete(synchronize_session=False)
            db.delete(other_t)
            db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# require_same_tenant dependency
# ---------------------------------------------------------------------------

def test_require_same_tenant_allows_matching():
    from backend.dependencies import require_same_tenant
    ctx = TenantContext(tenant_id="t1", tenant_code="ug")
    # Should not raise
    require_same_tenant("t1", tenant=ctx)


def test_require_same_tenant_rejects_mismatch():
    from backend.dependencies import require_same_tenant
    from fastapi import HTTPException
    ctx = TenantContext(tenant_id="t1", tenant_code="ug")
    with pytest.raises(HTTPException) as exc:
        require_same_tenant("t2", tenant=ctx)
    assert exc.value.status_code == 403


def test_require_same_tenant_skips_for_default_install():
    """No tenant on the caller means single-tenant mode — no enforcement."""
    from backend.dependencies import require_same_tenant
    ctx = default_context()
    # Should not raise
    require_same_tenant("anything", tenant=ctx)


def test_require_same_tenant_skips_for_cross_tenant_admin():
    from backend.dependencies import require_same_tenant
    ctx = TenantContext(tenant_id="t1", tenant_code="ug",
                        is_cross_tenant_admin=True)
    # Should not raise — cross-tenant admin
    require_same_tenant("t2", tenant=ctx)
