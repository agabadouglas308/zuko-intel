import math
from src.mce.core.mission import Mission
from src.mce.htn.planner import HTNPlanner

class PredictiveConstraintSolver:
    def __init__(self):
        self.violations = []
    def validate(self, mission: Mission):
        print("[PCS] Running constraint validation...")
        self.violations = []
        planner = HTNPlanner()
        planner.decompose(mission)

        for wp in mission.waypoints:
            if wp.z > mission.max_altitude:
                self.violations.append(f"Waypoint altitude {wp.z}m exceeds max {mission.max_altitude}m")

        total = 0.0
        prev = None
        for wp in mission.waypoints:
            if prev:
                total += math.sqrt((wp.x - prev.x)**2 + (wp.y - prev.y)**2 + (wp.z - prev.z)**2)
            prev = wp
        total += 20.0
        energy = total * 0.5
        margin = mission.battery_capacity - energy

        if margin < 0:
            self.violations.append(f"Battery depletion: Need {energy:.1f}Wh, have {mission.battery_capacity}Wh")
        else:
            print(f"[PCS] Battery margin: {margin:.1f}Wh ({margin/mission.battery_capacity*100:.0f}%)")

        for wp in mission.waypoints:
            if abs(wp.x) > 500 or abs(wp.y) > 500:
                self.violations.append(f"Waypoint ({wp.x}, {wp.y}) outside geofence (plus or minus 500m)")

        if self.violations:
            print("[PCS] FAIL: Violation detected.")
            for v in self.violations:
                print(f"  - {v}")
            return False
        else:
            print("[PCS] PASS: Mission certified.")
            return True
    def get_violations(self):
        return self.violations
