"""
Patrol scenario — three vehicles sweep a shared perimeter with a
shared sensor tower as a fixed observer.

Purpose: prove deconfliction + leader handoff on a routine mission.
"""
from typing import Any, Dict, List

from src.fleet.fleet import Fleet, FleetRole


def build() -> Dict[str, Any]:
    """
    Returns a scenario dict with:
      - fleet: a Fleet instance
      - mission: {name, mission_type, parameters, vehicle_ids}
      - notes: human-readable description
    """
    fleet = Fleet(name="Patrol Alpha")
    # Roles: leader coordinates, two followers sweep, one sensor observes
    fleet.add_member("v-leader", FleetRole.LEADER.value)
    fleet.add_member("v-follower-1", FleetRole.FOLLOWER.value)
    fleet.add_member("v-follower-2", FleetRole.FOLLOWER.value)
    fleet.add_member("v-tower", FleetRole.SENSOR.value)

    mission = {
        "name": "Perimeter Patrol (shared)",
        "mission_type": "perimeter",
        "parameters": {
            "polygon": [
                {"x": 100, "y": 0, "z": 25},
                {"x": 100, "y": 100, "z": 25},
                {"x": 0, "y": 100, "z": 25},
            ],
            "cruise_alt": 25,
            "loops": 2,
            "close_loop": True,
        },
        "vehicle_ids": ["v-leader", "v-follower-1", "v-follower-2"],
    }

    return {
        "name": "patrol",
        "fleet": fleet,
        "mission": mission,
        "notes": (
            "Three UAVs sweep a square perimeter twice. The tower "
            "provides overwatch. Deconfliction should hold all three "
            "on non-overlapping legs."
        ),
    }
