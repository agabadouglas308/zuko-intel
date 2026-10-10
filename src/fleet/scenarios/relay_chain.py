"""
Relay chain scenario — one vehicle loses comms, a relay is dispatched
to bridge the gap.

Purpose: prove relay reassignment + comms recovery.
"""
from typing import Any, Dict

from src.fleet.fleet import Fleet, FleetRole


def build() -> Dict[str, Any]:
    fleet = Fleet(name="Relay Charlie")
    fleet.add_member("v-leader", FleetRole.LEADER.value)
    fleet.add_member("v-follower", FleetRole.FOLLOWER.value)
    fleet.add_member("v-relay-candidate", FleetRole.FOLLOWER.value)

    mission = {
        "name": "Long-Range Recon (relay)",
        "mission_type": "waypoint_list",
        "parameters": {
            "waypoints": [
                {"x": 300, "y": 0, "z": 40},
                {"x": 300, "y": 300, "z": 40},
            ],
            "cruise_alt": 40,
        },
        "vehicle_ids": ["v-leader", "v-follower"],
    }

    return {
        "name": "relay_chain",
        "fleet": fleet,
        "mission": mission,
        "notes": (
            "Leader and follower push 300 m out. When the follower's "
            "comms drop, the relay candidate (within 200 m) is "
            "dispatched to the midpoint to bridge. Relay range is 200 m."
        ),
    }
