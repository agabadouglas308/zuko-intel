from src.mce.core.mission import Mission

class HTNPlanner:
    def __init__(self):
        self.task_graph = []
    def decompose(self, mission: Mission):
        print("[HTN] Decomposing mission...")
        self.task_graph = []
        if mission.waypoints and mission.waypoints[0].z > 0:
            self.task_graph.append({
                "type": "takeoff",
                "altitude": mission.waypoints[0].z,
                "description": f"Climb to {mission.waypoints[0].z}m AGL"
            })
        for idx, wp in enumerate(mission.waypoints):
            self.task_graph.append({
                "type": "navigate",
                "waypoint": f"WP_{idx+1}",
                "x": wp.x,
                "y": wp.y,
                "z": wp.z,
                "description": f"Navigate to WP_{idx+1} ({wp.x}, {wp.y})"
            })
        if mission.waypoints:
            last = mission.waypoints[-1]
            if last.z > 0:
                self.task_graph.append({"type": "land", "description": f"Landing from {last.z}m"})
            else:
                self.task_graph.append({"type": "land", "description": "Landing at current position"})
        print(f"[HTN] Decomposed into {len(self.task_graph)} primitive tasks.")
        return self.task_graph
    def get_plan_summary(self):
        return self.task_graph
