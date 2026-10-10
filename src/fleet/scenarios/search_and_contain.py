"""
Search-and-contain scenario — a wide search pattern followed by a
containment response when a perception event fires.

Purpose: prove dynamic reallocation + swarm effector freeze.
"""
from typing import Any, Dict

from src.fleet.fleet import Fleet, FleetRole


def build() -> Dict[str, Any]:
    fleet = Fleet(name="Response Bravo")
    fleet.add_member("v-searcher-1", FleetRole.LEADER.value)
    fleet.add_member("v-searcher-2", FleetRole.FOLLOWER.value)
    fleet.add_member("v-effector", FleetRole.EFFECTOR.value)

    mission = {
        "name": "Search and Contain (reactive)",
        "mission_type": "search",
        "parameters": {
            "center": {"x": 0, "y": 0},
            "width": 200,
            "height": 200,
            "spacing": 30,
            "cruise_alt": 30,
        },
        "vehicle_ids": ["v-searcher-1", "v-searcher-2"],
    }

    return {
        "name": "search_and_contain",
        "fleet": fleet,
        "mission": mission,
        "notes": (
            "Two searchers sweep a 200x200 zone. When a perception "
            "event fires, an effector vehicle (v-effector) is available "
            "to respond. Swarm policy will freeze nearby searchers when "
            "the effector fires."
        ),
    }
