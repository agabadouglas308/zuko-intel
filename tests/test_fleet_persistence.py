"""
Fleet persistence — service round-trip through the DB.
"""
import uuid
import pytest

from backend.services.fleet_service import fleet_service
from src.fleet import Fleet, FleetRole, fleet_registry


def test_save_and_load_fleet():
    f = Fleet(id=str(uuid.uuid4()), name=f"Persist {uuid.uuid4().hex[:6]}")
    f.add_member("v1", FleetRole.LEADER.value)
    f.add_member("v2", FleetRole.FOLLOWER.value)

    fleet_service.save_fleet(f)

    # Clear the in-memory cache and rehydrate from DB
    fleet_registry.clear()
    fleet_service.load_all()

    restored = fleet_registry.get(f.id)
    assert restored is not None
    assert restored.name == f.name
    assert len(restored.members) == 2
    assert restored.get_leader().vehicle_id == "v1"


def test_delete_removes_from_db_and_memory():
    f = Fleet(id=str(uuid.uuid4()), name="To Delete")
    f.add_member("v1")
    fleet_service.save_fleet(f)
    assert fleet_registry.get(f.id) is not None

    assert fleet_service.delete_fleet(f.id) is True
    assert fleet_registry.get(f.id) is None

    # Reload — should still be gone
    fleet_registry.clear()
    fleet_service.load_all()
    assert fleet_registry.get(f.id) is None


def test_event_persists_across_reload():
    f = Fleet(id=str(uuid.uuid4()), name="Event Persist")
    f.add_member("v1", FleetRole.LEADER.value)
    fleet_service.save_fleet(f)

    ev = fleet_service.append_event(
        fleet_id=f.id,
        kind="promote_leader",
        vehicle_id="v1",
        reason="test reason",
        details={"k": "v"},
        actor="test",
    )

    # Clear the buffer, reload from DB
    from src.fleet.events import fleet_event_buffer
    fleet_event_buffer.clear(f.id)
    fleet_service.load_all()

    items = fleet_service.list_events(f.id)
    assert len(items) >= 1
    found = [i for i in items if i["id"] == ev.id]
    assert len(found) == 1
    assert found[0]["kind"] == "promote_leader"
    assert found[0]["reason"] == "test reason"
