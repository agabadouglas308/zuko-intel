"""
Phase 9.3 — lifecycle transitions + correlation tests.
"""
import uuid
import time

from src.tracks import TrackStatus


def test_track_status_values():
    assert TrackStatus.NEW.value == "new"
    assert TrackStatus.TRACKING.value == "tracking"
    assert TrackStatus.LOST.value == "lost"
    assert TrackStatus.ENGAGED.value == "engaged"
    assert TrackStatus.RESOLVED.value == "resolved"
    assert TrackStatus.DISMISSED.value == "dismissed"


def test_active_statuses_constant():
    from src.tracks import ACTIVE_STATUSES
    assert "new" in ACTIVE_STATUSES
    assert "tracking" in ACTIVE_STATUSES
    assert "engaged" in ACTIVE_STATUSES
    assert "resolved" not in ACTIVE_STATUSES
    assert "dismissed" not in ACTIVE_STATUSES


def test_track_is_active_method():
    from src.tracks import Track
    t = Track(status="new")
    assert t.is_active()
    t.status = "lost"
    assert not t.is_active()


def test_track_service_has_correlate_chain():
    from backend.services.track_service import track_service
    assert hasattr(track_service, "correlate_chain")
    assert hasattr(track_service, "get_chain_for_track")


def test_track_maintenance_has_expected_config():
    from backend.services.track_maintenance import track_maintenance
    assert track_maintenance.lost_after_s == 60
    assert track_maintenance.resolved_after_s == 900
    assert track_maintenance.promote_min_updates == 2
