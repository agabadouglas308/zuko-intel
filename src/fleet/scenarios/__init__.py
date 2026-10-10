"""
Scenario library — reusable multi-vehicle simulation setups.

Each scenario module exposes build() → dict with:
    name      scenario id
    fleet     a Fleet instance
    mission   {name, mission_type, parameters, vehicle_ids}
    notes     one-line description

The runner CLI (scripts/run_scenario.py) loads a scenario by name,
populates the fleet registry, spins up the vehicles in the simulator,
launches the mission via the backend API, and prints the timeline.
"""
from src.fleet.scenarios import patrol, search_and_contain, relay_chain

SCENARIOS = {
    "patrol": patrol,
    "search_and_contain": search_and_contain,
    "relay_chain": relay_chain,
}


def list_scenarios():
    return sorted(SCENARIOS.keys())


def load(name: str):
    if name not in SCENARIOS:
        raise KeyError(f"Unknown scenario '{name}'. Available: {list_scenarios()}")
    return SCENARIOS[name].build()


__all__ = ["SCENARIOS", "list_scenarios", "load"]
