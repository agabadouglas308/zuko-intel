"""Phase 11.3 — air-gap mode."""
import os
import time

import pytest

from src.system.airgap import AirgapState, airgap, host_is_external, EXTERNAL_HOSTS


# ---------------------------------------------------------------------------
# Runtime state
# ---------------------------------------------------------------------------

def test_airgap_defaults_disabled():
    a = AirgapState()
    assert a.enabled is False


def test_read_env_disabled(monkeypatch):
    monkeypatch.setenv("AIRGAP_MODE", "0")
    a = AirgapState()
    a.read_env()
    assert a.enabled is False


@pytest.mark.parametrize("val", ["1", "true", "TRUE", "yes", "on", "Yes"])
def test_read_env_enabled_variants(monkeypatch, val):
    monkeypatch.setenv("AIRGAP_MODE", val)
    a = AirgapState()
    a.read_env()
    assert a.enabled is True


@pytest.mark.parametrize("val", ["0", "false", "off", "", "nope"])
def test_read_env_disabled_variants(monkeypatch, val):
    monkeypatch.setenv("AIRGAP_MODE", val)
    a = AirgapState()
    a.read_env()
    assert a.enabled is False


def test_record_block_counter():
    a = AirgapState(enabled=True)
    a.record_block("weather_service")
    a.record_block("weather_service")
    a.record_block("llm_advisor")
    counts = a.blocked_counts()
    assert counts["weather_service"] == 2
    assert counts["llm_advisor"] == 1


def test_snapshot_shape():
    a = AirgapState(enabled=True, started_at=time.time())
    a.record_block("weather_service")
    s = a.snapshot()
    for k in ("enabled", "started_at", "uptime_s", "blocked", "external_hosts"):
        assert k in s
    assert s["enabled"] is True
    assert s["blocked"]["weather_service"] == 1


# ---------------------------------------------------------------------------
# Host classification
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("host,expected", [
    ("api.open-meteo.com", "weather_service"),
    ("opensky-network.org", "airspace_service"),
    ("davidmegginson.github.io", "airspace_service"),
    ("api.groq.com", "llm_advisor"),
])
def test_host_classification(host, expected):
    assert host_is_external(host) == expected


def test_unknown_host_is_not_external():
    assert host_is_external("localhost") is None
    assert host_is_external("127.0.0.1") is None
    assert host_is_external("example.com") is None


def test_empty_host_is_none():
    assert host_is_external("") is None


def test_external_hosts_registry_shape():
    assert len(EXTERNAL_HOSTS) >= 4
    for host, service in EXTERNAL_HOSTS.items():
        assert isinstance(host, str)
        assert isinstance(service, str)


# ---------------------------------------------------------------------------
# Services respect air-gap
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_weather_returns_fallback_in_airgap(monkeypatch):
    from src.system.airgap import airgap as global_airgap
    from backend.services.weather_service import WeatherService

    monkeypatch.setattr(global_airgap, "enabled", True)
    w = WeatherService()
    result = await w.get()
    assert result["source"] == "airgap_fallback"
    assert result["wind_speed_mps"] == 0.0


@pytest.mark.asyncio
async def test_airspace_blocks_fetch_in_airgap(monkeypatch):
    """
    Air-gap blocks the fetch, not the cache read. Force the fetch
    path (no cache) and verify it returns empty + counts the block.
    """
    from src.system.airgap import airgap as global_airgap
    from backend.services.airspace_service import AirspaceService

    monkeypatch.setattr(global_airgap, "enabled", True)

    a = AirspaceService()
    a._airports_loaded = False
    a._airports = []
    a._load_airports_from_cache = lambda: False

    airports = await a.get_airports()
    assert airports == []
    assert global_airgap.blocked_counts().get("airspace_service", 0) >= 1


@pytest.mark.asyncio
async def test_airspace_cache_usable_in_airgap(monkeypatch):
    """
    A cached airport list is fine to serve — no external fetch happens.
    We mock the cache loader so the test does not depend on whatever
    JSON happens to be on disk.
    """
    from src.system.airgap import airgap as global_airgap
    from backend.services.airspace_service import AirspaceService

    monkeypatch.setattr(global_airgap, "enabled", True)
    a = AirspaceService()
    a._airports_loaded = True
    a._airports = [{"id": "TEST", "name": "Test Airport", "lat": 51.5, "lng": -0.1}]
    # Return True so get_airports() takes the "cache hit" branch and
    # returns _airports as-is.
    a._load_airports_from_cache = lambda: True

    airports = await a.get_airports()
    assert len(airports) == 1
    assert airports[0]["id"] == "TEST"


@pytest.mark.asyncio
async def test_airspace_aircraft_empty_in_airgap(monkeypatch):
    """Live aircraft are never cached — air-gap must return an empty list."""
    from src.system.airgap import airgap as global_airgap
    from backend.services.airspace_service import AirspaceService

    monkeypatch.setattr(global_airgap, "enabled", True)
    a = AirspaceService()
    aircraft = await a.get_aircraft(force=True)
    assert aircraft == []


def test_llm_advisor_not_available_in_airgap(monkeypatch):
    from src.system.airgap import airgap as global_airgap
    from src.mce.llm.advisor import MissionAdvisor

    monkeypatch.setattr(global_airgap, "enabled", True)
    a = MissionAdvisor()
    assert a.is_available() is False


def test_llm_interpret_returns_stub_in_airgap(monkeypatch):
    from src.system.airgap import airgap as global_airgap
    from src.mce.llm.advisor import MissionAdvisor

    monkeypatch.setattr(global_airgap, "enabled", True)
    a = MissionAdvisor()
    result = a.interpret_objective("inspect the tower")
    assert result["mission_type"] == "custom"
    assert result["confidence"] == 0.0
    assert "air-gap" in result["reasoning"]
