import uuid
from datetime import datetime, timedelta

import pytest
from src.util.time import utcnow


pytestmark = pytest.mark.asyncio


async def _insert_orphaned_mission(age_seconds: int):
    """Insert a mission directly into the DB in 'executing' state with an old heartbeat."""
    from backend.database import SessionLocal
    from backend.models import MissionV2 as Mission, MissionState, User

    db = SessionLocal()
    try:
        test_user = db.query(User).filter(User.username == "test_admin").first()
        mission = Mission(
            id=str(uuid.uuid4()),
            name=f"orphan_{uuid.uuid4().hex[:6]}",
            mission_type="search",
            objective="test orphan",
            state=MissionState.EXECUTING,
            plan=[],
            constraints={},
            assigned_vehicles=[],
            created_by="test",
            tenant_id=test_user.tenant_id if test_user else None,
            started_at=utcnow() - timedelta(seconds=age_seconds),
            last_heartbeat=utcnow() - timedelta(seconds=age_seconds),
        )
        db.add(mission)
        db.commit()
        db.refresh(mission)
        return mission.id
    finally:
        db.close()


async def test_recovery_marks_stale_mission_failed(client, admin_headers):
    mid = await _insert_orphaned_mission(age_seconds=600)  # 10 min old

    from backend.services.recovery_service import recovery_service
    recovered = recovery_service.recover_orphaned_missions()
    assert len(recovered) >= 1
    ids = [r["mission_id"] for r in recovered]
    assert mid in ids

    r = await client.get(f"/missions/{mid}", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["state"] == "failed"
    assert "restart" in (r.json().get("error_message") or "").lower()


async def test_recovery_skips_fresh_mission(client, admin_headers):
    # 5 seconds old — should NOT be recovered
    mid = await _insert_orphaned_mission(age_seconds=5)

    from backend.services.recovery_service import recovery_service
    recovered = recovery_service.recover_orphaned_missions()
    ids = [r["mission_id"] for r in recovered]
    assert mid not in ids

    r = await client.get(f"/missions/{mid}", headers=admin_headers)
    assert r.json()["state"] == "executing"


async def test_recovery_emits_event(client, admin_headers):
    mid = await _insert_orphaned_mission(age_seconds=600)

    from backend.services.recovery_service import recovery_service
    recovery_service.recover_orphaned_missions()

    r = await client.get(f"/missions/{mid}/events", headers=admin_headers)
    types = [e["event_type"] for e in r.json()]
    assert "mission_recovered_as_failed" in types
