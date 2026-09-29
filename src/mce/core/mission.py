from dataclasses import dataclass, field
from typing import List
import uuid, json

@dataclass
class Waypoint:
    x: float
    y: float
    z: float
    tolerance: float = 2.0

@dataclass
class Mission:
    mission_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = "Unnamed Mission"
    waypoints: List[Waypoint] = field(default_factory=list)
    battery_capacity: float = 100.0
    max_altitude: float = 120.0

    @classmethod
    def from_json(cls, path):
        with open(path) as f:
            data = json.load(f)
        return cls(
            name=data.get('name', 'Unnamed'),
            waypoints=[Waypoint(**wp) for wp in data.get('waypoints', [])],
            battery_capacity=data.get('battery_capacity', 100.0),
            max_altitude=data.get('max_altitude', 120.0)
        )
    def to_dict(self):
        return {
            "mission_id": self.mission_id,
            "name": self.name,
            "waypoints": [{"x": w.x, "y": w.y, "z": w.z, "tolerance": w.tolerance} for w in self.waypoints],
            "battery_capacity": self.battery_capacity,
            "max_altitude": self.max_altitude
        }
