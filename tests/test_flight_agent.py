"""
Tests for the FlightAgent, MissionCache, and a fake backend.
"""
import asyncio
import os
import tempfile
import uuid

import pytest

from src.agent_runtime.mission_cache import MissionCache, MissionCacheError
from src.agent_runtime.flight_agent import FlightAgent, AgentState


# ---------------------------------------------------------------------------
# Cache tests
# ---------------------------------------------------------------------------

def test_cache_save_and_load():
    with tempfile.TemporaryDirectory() as tmp:
        c = MissionCache(cache_dir=tmp)
        mid = "test-" + uuid.uuid4().hex[:6]
        plan = {"tasks": [{"task_type": "takeoff", "parameters": {"altitude": 20}}]}
        c.save(mid, plan)
        loaded = c.load(mid)
        assert loaded["plan"] == plan


def test_cache_integrity_check():
    with tempfile.TemporaryDirectory() as tmp:
        c = MissionCache(cache_dir=tmp)
        mid = "tampered"
        c.save(mid, {"tasks": []})
        path = os.path.join(tmp, f"{mid}.json")
        import json
        with open(path) as f:
            data = json.load(f)
        data["plan"] = {"tasks": [{"task_type": "land"}]}
        with open(path, "w") as f:
            json.dump(data, f)
        with pytest.raises(MissionCacheError):
            c.load(mid)


def test_cache_active_pointer():
    with tempfile.TemporaryDirectory() as tmp:
        c = MissionCache(cache_dir=tmp)
        assert c.get_active() is None
        c.set_active("mission-x")
        assert c.get_active() == "mission-x"
        c.set_active(None)
        assert c.get_active() is None


def test_cache_list_and_delete():
    with tempfile.TemporaryDirectory() as tmp:
        c = MissionCache(cache_dir=tmp)
        c.save("a", {"tasks": []})
        c.save("b", {"tasks": []})
        assert set(c.list_cached()) >= {"a", "b"}
        assert c.delete("a") is True
        assert "a" not in c.list_cached()


# ---------------------------------------------------------------------------
# Smarter fake backend: responds to commands, not to a fixed sequence.
# This decouples the telemetry loop and the task poll, which is how a
# real backend behaves.
# ---------------------------------------------------------------------------

class FakeBackend:
    def __init__(self, initial_battery: float = 100.0):
        self.commands = []
        self._last_action = None
        self._battery = initial_battery

    async def send_command(self, action, params):
        self.commands.append((action, params))
        self._last_action = action
        return True

    async def read_telemetry(self):
        mapping = {
            "takeoff": "hovering",
            "navigate": "hovering",
            "hover": "hovering",
            "land": "landed",
            "rtl": "flying",
            "abort": "landing",
        }
        status = mapping.get(self._last_action, "idle")
        return {"status": status, "battery": self._battery}

    def info(self):
        return {"kind": "fake"}


# ---------------------------------------------------------------------------
# Agent tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_agent_starts_idle():
    backend = FakeBackend()
    with tempfile.TemporaryDirectory() as tmp:
        agent = FlightAgent(backend=backend, cache=MissionCache(cache_dir=tmp))
        assert agent.state == AgentState.IDLE
        await agent.start()
        assert agent.state == AgentState.READY
        await agent.stop()


@pytest.mark.asyncio
async def test_agent_executes_simple_plan():
    backend = FakeBackend(initial_battery=100.0)
    with tempfile.TemporaryDirectory() as tmp:
        agent = FlightAgent(backend=backend, cache=MissionCache(cache_dir=tmp))
        await agent.start()
        try:
            mid = "m-" + uuid.uuid4().hex[:6]
            agent.load_mission(mid, {
                "tasks": [
                    {"task_type": "takeoff", "parameters": {"altitude": 20}},
                    {"task_type": "land", "parameters": {}},
                ]
            })
            await agent.execute_mission(mid)

            # Wait up to 5 seconds for completion
            for _ in range(100):
                await asyncio.sleep(0.05)
                if agent.state in (AgentState.COMPLETED, AgentState.FAILED, AgentState.GUARDING):
                    break

            assert agent.state == AgentState.COMPLETED, agent.status()
            assert ("takeoff", {"altitude": 20}) in backend.commands
            assert any(c[0] == "land" for c in backend.commands)
        finally:
            await agent.stop()


@pytest.mark.asyncio
async def test_agent_aborts_on_low_battery():
    backend = FakeBackend(initial_battery=5.0)
    with tempfile.TemporaryDirectory() as tmp:
        agent = FlightAgent(backend=backend, cache=MissionCache(cache_dir=tmp))
        await agent.start()
        try:
            mid = "low-bat"
            agent.load_mission(mid, {
                "tasks": [{"task_type": "takeoff", "parameters": {"altitude": 20}}]
            })
            await agent.execute_mission(mid)

            for _ in range(100):
                await asyncio.sleep(0.05)
                if agent.state in (AgentState.GUARDING, AgentState.FAILED, AgentState.COMPLETED):
                    break

            assert agent.state == AgentState.GUARDING, agent.status()
            # The guard should have issued an RTL, not continued the mission.
            assert any(c[0] == "rtl" for c in backend.commands)
        finally:
            await agent.stop()


@pytest.mark.asyncio
async def test_agent_status_reports_backend():
    backend = FakeBackend()
    with tempfile.TemporaryDirectory() as tmp:
        agent = FlightAgent(backend=backend, cache=MissionCache(cache_dir=tmp))
        s = agent.status()
        assert s["state"] == "idle"
        assert s["backend"]["kind"] == "fake"
        assert "cached_missions" in s
