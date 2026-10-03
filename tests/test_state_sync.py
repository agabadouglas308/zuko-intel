"""
Tests for the ground/drone state reconciliation service.
"""
import time

from src.agent_runtime.state_sync import (
    StateSyncService,
    DroneSyncLog,
    SyncState,
)


def test_create_and_ack():
    g = StateSyncService()
    rec = g.register_sent("approval", mission_id="m-1", payload_summary="approved")
    assert rec.state == SyncState.PENDING

    updated = g.mark_acked(rec.sync_id, executed=True)
    assert updated.state == SyncState.EXECUTED
    assert updated.acked_at is not None


def test_ack_without_execution():
    g = StateSyncService()
    rec = g.register_sent("command", mission_id="m-2")
    updated = g.mark_acked(rec.sync_id, executed=False)
    assert updated.state == SyncState.DELIVERED_NOT_EXECUTED


def test_mark_acked_unknown_sync_id_returns_none():
    g = StateSyncService()
    assert g.mark_acked("nonexistent") is None


def test_reconcile_all_delivered():
    g = StateSyncService()
    r1 = g.register_sent("approval", mission_id="m-1")
    r2 = g.register_sent("command", mission_id="m-1")

    drone_log = {
        r1.sync_id: {"executed": True, "acked_at": time.time()},
        r2.sync_id: {"executed": True, "acked_at": time.time()},
    }
    summary = g.reconcile(drone_log)
    assert set(summary["delivered_and_executed"]) == {r1.sync_id, r2.sync_id}
    assert summary["not_delivered"] == []
    assert g.get(r1.sync_id).state == SyncState.EXECUTED


def test_reconcile_missing_is_not_delivered():
    g = StateSyncService()
    r1 = g.register_sent("approval", mission_id="m-1")
    r2 = g.register_sent("command", mission_id="m-1")

    # Drone only saw r1
    drone_log = {r1.sync_id: {"executed": True, "acked_at": time.time()}}
    summary = g.reconcile(drone_log)

    assert r1.sync_id in summary["delivered_and_executed"]
    assert r2.sync_id in summary["not_delivered"]
    assert g.get(r2.sync_id).state == SyncState.NOT_DELIVERED


def test_reconcile_delivered_not_executed():
    g = StateSyncService()
    r = g.register_sent("command", mission_id="m-1")
    drone_log = {r.sync_id: {"executed": False, "acked_at": time.time()}}
    summary = g.reconcile(drone_log)
    assert r.sync_id in summary["delivered_not_executed"]
    assert g.get(r.sync_id).state == SyncState.DELIVERED_NOT_EXECUTED


def test_already_resolved_records_are_skipped():
    g = StateSyncService()
    r = g.register_sent("approval")
    g.mark_acked(r.sync_id, executed=True)

    # Now reconcile with a stale log that says "not executed"
    summary = g.reconcile({r.sync_id: {"executed": False, "acked_at": time.time()}})
    # Should not have been touched
    assert g.get(r.sync_id).state == SyncState.EXECUTED
    assert r.sync_id not in summary["delivered_not_executed"]


def test_pending_and_stats():
    g = StateSyncService()
    r1 = g.register_sent("approval")
    r2 = g.register_sent("command")
    g.mark_acked(r1.sync_id, executed=True)

    pending_ids = [r.sync_id for r in g.pending()]
    assert r2.sync_id in pending_ids
    assert r1.sync_id not in pending_ids

    stats = g.stats()
    assert stats.get("pending", 0) >= 1
    assert stats.get("executed", 0) >= 1


def test_drone_log_record_and_since():
    log = DroneSyncLog()
    t0 = time.time()
    log.record("s1", executed=True)
    log.record("s2", executed=False)

    all_entries = log.all()
    assert set(all_entries.keys()) == {"s1", "s2"}

    recent = log.since(t0)
    assert set(recent.keys()) == {"s1", "s2"}

    # A query from the future yields nothing
    future = log.since(t0 + 60)
    assert future == {}


def test_drone_log_pruning_not_implemented_yet():
    """
    The drone log currently grows unbounded. This test documents that
    behaviour so that future pruning is a deliberate change.
    """
    log = DroneSyncLog()
    for i in range(1000):
        log.record(f"s{i}", executed=True)
    assert len(log) == 1000
