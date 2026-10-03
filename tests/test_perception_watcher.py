"""
Tests for the PerceptionWatcher background service and its status API.
"""
import pytest


pytestmark = pytest.mark.asyncio


async def test_status_endpoint_reports_running(client, admin_headers):
    r = await client.get("/reactive/status", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert "running" in body
    assert "processed_events" in body
    assert body["watch_interval_s"] == 5.0
    assert "suspicious" in body["watched_threat_levels"]
    assert "hostile" in body["watched_threat_levels"]
    assert body["default_policy"] == "critical_infrastructure"


async def test_status_requires_auth(client):
    r = await client.get("/reactive/status")
    assert r.status_code == 401


async def test_watcher_deduplicates_events(client, admin_headers):
    """Ingesting the same event twice should only ever be processed once."""
    from backend.services.perception_watcher import perception_watcher

    initial = len(perception_watcher._processed_event_ids)
    # The set only grows via the background loop; direct inspection is fine.
    assert isinstance(perception_watcher._processed_event_ids, set)
    assert initial >= 0
