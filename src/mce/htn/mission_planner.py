"""
Mission-aware HTN planner.

Decomposes a high-level mission (type + objective + parameters) into a
deterministic task graph. Every task is a primitive action that the MCE
executor can hand to a vehicle through the simulation API.

No randomness. Same input always yields the same plan.
"""

import uuid
from typing import List, Dict, Any


class MissionHTNPlanner:
    def __init__(self):
        pass

    def plan(self, mission_type: str, objective: str, parameters: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Build a task graph from a mission request.

        Each task:
            {
              "id": "<uuid>",
              "order_index": int,
              "task_type": "takeoff" | "navigate" | "hover" | "land" | "inspect" | "wait",
              "parameters": {...},
              "depends_on": [task_id, ...]
            }
        """
        mt = (mission_type or "custom").lower()

        if mt == "inspect":
            return self._plan_inspect(parameters)
        if mt == "patrol":
            return self._plan_patrol(parameters)
        if mt == "search":
            return self._plan_search(parameters)
        if mt == "deliver":
            return self._plan_deliver(parameters)
        if mt == "perimeter":
            return self._plan_perimeter(parameters)
        if mt == "grid_scan":
            return self._plan_grid_scan(parameters)
        if mt == "waypoint_list":
            return self._plan_waypoint_list(parameters)
        if mt == "survey":
            return self._plan_survey(parameters)
        if mt == "response":
            return self._plan_response(parameters)
        return self._plan_custom(parameters)

    # ---------- Mission templates ----------

    def _plan_inspect(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Fly to a point, descend to inspection altitude, hover, then RTL and land.
        Expected params: { "target": {"x": ..., "y": ..., "z": ...},
                           "cruise_alt": 20.0, "inspect_alt": 8.0, "hover_seconds": 10 }
        """
        target = params.get("target", {"x": 0, "y": 0, "z": 0})
        cruise_alt = float(params.get("cruise_alt", 20.0))
        inspect_alt = float(params.get("inspect_alt", 8.0))
        hover_secs = int(params.get("hover_seconds", 10))

        tasks = []
        t_takeoff = self._task("takeoff", {"altitude": cruise_alt})
        tasks.append(t_takeoff)

        t_cruise = self._task(
            "navigate",
            {"x": target["x"], "y": target["y"], "z": cruise_alt},
            depends_on=[t_takeoff["id"]],
        )
        tasks.append(t_cruise)

        t_descend = self._task(
            "navigate",
            {"x": target["x"], "y": target["y"], "z": inspect_alt},
            depends_on=[t_cruise["id"]],
        )
        tasks.append(t_descend)

        t_hover = self._task(
            "hover",
            {"seconds": hover_secs},
            depends_on=[t_descend["id"]],
        )
        tasks.append(t_hover)

        t_rtl = self._task(
            "navigate",
            {"x": 0, "y": 0, "z": cruise_alt},
            depends_on=[t_hover["id"]],
        )
        tasks.append(t_rtl)

        t_land = self._task("land", {}, depends_on=[t_rtl["id"]])
        tasks.append(t_land)

        return self._index(tasks)

    def _plan_patrol(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Take off once, loop through waypoints, RTL, land.
        Expected params: { "waypoints": [{"x":..., "y":..., "z":...}, ...],
                           "cruise_alt": 20.0, "loops": 1 }
        """
        waypoints = params.get("waypoints", [])
        cruise_alt = float(params.get("cruise_alt", 20.0))
        loops = int(params.get("loops", 1))

        tasks = []
        t_takeoff = self._task("takeoff", {"altitude": cruise_alt})
        tasks.append(t_takeoff)
        prev = t_takeoff["id"]

        for _ in range(max(loops, 1)):
            for wp in waypoints:
                t = self._task(
                    "navigate",
                    {"x": wp["x"], "y": wp["y"], "z": wp.get("z", cruise_alt)},
                    depends_on=[prev],
                )
                tasks.append(t)
                prev = t["id"]

        t_rtl = self._task("navigate", {"x": 0, "y": 0, "z": cruise_alt}, depends_on=[prev])
        tasks.append(t_rtl)
        t_land = self._task("land", {}, depends_on=[t_rtl["id"]])
        tasks.append(t_land)
        return self._index(tasks)

    def _plan_search(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Lawnmower grid search over a rectangular area.
        Expected params: { "center": {"x":..., "y":...},
                           "width": 100, "height": 100,
                           "spacing": 20, "cruise_alt": 25.0 }
        """
        center = params.get("center", {"x": 0, "y": 0})
        width = float(params.get("width", 100))
        height = float(params.get("height", 100))
        spacing = float(params.get("spacing", 20))
        cruise_alt = float(params.get("cruise_alt", 25.0))

        x0 = center["x"] - width / 2
        x1 = center["x"] + width / 2
        y0 = center["y"] - height / 2
        y1 = center["y"] + height / 2

        rows = max(int(height / spacing), 1)
        waypoints = []
        for i in range(rows + 1):
            y = y0 + i * spacing
            if i % 2 == 0:
                waypoints.append({"x": x0, "y": y, "z": cruise_alt})
                waypoints.append({"x": x1, "y": y, "z": cruise_alt})
            else:
                waypoints.append({"x": x1, "y": y, "z": cruise_alt})
                waypoints.append({"x": x0, "y": y, "z": cruise_alt})

        tasks = []
        t_takeoff = self._task("takeoff", {"altitude": cruise_alt})
        tasks.append(t_takeoff)
        prev = t_takeoff["id"]
        for wp in waypoints:
            t = self._task(
                "navigate",
                {"x": wp["x"], "y": wp["y"], "z": wp["z"]},
                depends_on=[prev],
            )
            tasks.append(t)
            prev = t["id"]

        t_rtl = self._task("navigate", {"x": 0, "y": 0, "z": cruise_alt}, depends_on=[prev])
        tasks.append(t_rtl)
        t_land = self._task("land", {}, depends_on=[t_rtl["id"]])
        tasks.append(t_land)
        return self._index(tasks)

    def _plan_deliver(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Pickup → dropoff. Simplified: fly to pickup, hover, fly to dropoff, hover, RTL, land.
        Expected params: { "pickup": {"x":..., "y":..., "z":...},
                           "dropoff": {"x":..., "y":..., "z":...},
                           "cruise_alt": 20.0, "hover_seconds": 5 }
        """
        pickup = params.get("pickup", {"x": 0, "y": 0, "z": 10})
        dropoff = params.get("dropoff", {"x": 0, "y": 0, "z": 10})
        cruise_alt = float(params.get("cruise_alt", 20.0))
        hover_secs = int(params.get("hover_seconds", 5))

        tasks = []
        t_takeoff = self._task("takeoff", {"altitude": cruise_alt})
        tasks.append(t_takeoff)

        t_to_pickup = self._task(
            "navigate",
            {"x": pickup["x"], "y": pickup["y"], "z": pickup.get("z", 10)},
            depends_on=[t_takeoff["id"]],
        )
        tasks.append(t_to_pickup)

        t_pickup_hover = self._task(
            "hover", {"seconds": hover_secs}, depends_on=[t_to_pickup["id"]]
        )
        tasks.append(t_pickup_hover)

        t_to_dropoff = self._task(
            "navigate",
            {"x": dropoff["x"], "y": dropoff["y"], "z": dropoff.get("z", 10)},
            depends_on=[t_pickup_hover["id"]],
        )
        tasks.append(t_to_dropoff)

        t_drop_hover = self._task(
            "hover", {"seconds": hover_secs}, depends_on=[t_to_dropoff["id"]]
        )
        tasks.append(t_drop_hover)

        t_rtl = self._task("navigate", {"x": 0, "y": 0, "z": cruise_alt}, depends_on=[t_drop_hover["id"]])
        tasks.append(t_rtl)
        t_land = self._task("land", {}, depends_on=[t_rtl["id"]])
        tasks.append(t_land)
        return self._index(tasks)

    def _plan_perimeter(self, params):
        polygon = params.get("polygon", [])
        cruise_alt = float(params.get("cruise_alt", 25.0))
        loops = max(int(params.get("loops", 1)), 1)
        close_loop = bool(params.get("close_loop", True))

        if not polygon:
            return self._plan_custom(params)

        tasks = []
        t_takeoff = self._task("takeoff", {"altitude": cruise_alt})
        tasks.append(t_takeoff)
        prev = t_takeoff["id"]

        for loop_index in range(loops):
            for wp in polygon:
                t = self._task(
                    "navigate",
                    {"x": wp["x"], "y": wp["y"], "z": wp.get("z", cruise_alt)},
                    depends_on=[prev],
                )
                tasks.append(t)
                prev = t["id"]
            if close_loop:
                first = polygon[0]
                t = self._task(
                    "navigate",
                    {"x": first["x"], "y": first["y"], "z": first.get("z", cruise_alt)},
                    depends_on=[prev],
                )
                tasks.append(t)
                prev = t["id"]

        t_rtl = self._task("navigate", {"x": 0, "y": 0, "z": cruise_alt}, depends_on=[prev])
        tasks.append(t_rtl)
        t_land = self._task("land", {}, depends_on=[t_rtl["id"]])
        tasks.append(t_land)
        return self._index(tasks)

    def _plan_grid_scan(self, params):
        center = params.get("center", {"x": 0, "y": 0})
        width = float(params.get("width", 200))
        height = float(params.get("height", 200))
        spacing = float(params.get("spacing", 15))
        overlap_pct = float(params.get("overlap_pct", 20))
        cruise_alt = float(params.get("cruise_alt", 30.0))
        sweep_axis = params.get("sweep_axis", "x")

        effective_spacing = max(spacing * (1 - overlap_pct / 100.0), 1.0)

        x0 = center["x"] - width / 2
        x1 = center["x"] + width / 2
        y0 = center["y"] - height / 2
        y1 = center["y"] + height / 2

        if sweep_axis == "x":
            rows = max(int(height / effective_spacing) + 1, 2)
            waypoints = []
            for i in range(rows):
                y = y0 + i * effective_spacing
                if i % 2 == 0:
                    waypoints.append({"x": x0, "y": y, "z": cruise_alt})
                    waypoints.append({"x": x1, "y": y, "z": cruise_alt})
                else:
                    waypoints.append({"x": x1, "y": y, "z": cruise_alt})
                    waypoints.append({"x": x0, "y": y, "z": cruise_alt})
        else:
            cols = max(int(width / effective_spacing) + 1, 2)
            waypoints = []
            for i in range(cols):
                x = x0 + i * effective_spacing
                if i % 2 == 0:
                    waypoints.append({"x": x, "y": y0, "z": cruise_alt})
                    waypoints.append({"x": x, "y": y1, "z": cruise_alt})
                else:
                    waypoints.append({"x": x, "y": y1, "z": cruise_alt})
                    waypoints.append({"x": x, "y": y0, "z": cruise_alt})

        return self._waypoint_mission(waypoints, cruise_alt)

    def _plan_waypoint_list(self, params):
        waypoints = params.get("waypoints", [])
        cruise_alt = float(params.get("cruise_alt", 20.0))
        return self._waypoint_mission(waypoints, cruise_alt)

    def _plan_survey(self, params):
        center = params.get("center", {"x": 0, "y": 0})
        width = float(params.get("width", 200))
        height = float(params.get("height", 200))
        spacing = float(params.get("spacing", 20))
        cruise_alt = float(params.get("cruise_alt", 30.0))
        capture_alt = float(params.get("capture_alt", 15.0))
        hover_seconds = int(params.get("hover_seconds", 3))

        x0 = center["x"] - width / 2
        x1 = center["x"] + width / 2
        y0 = center["y"] - height / 2
        y1 = center["y"] + height / 2

        rows = max(int(height / max(spacing, 1)) + 1, 2)
        grid = []
        for i in range(rows):
            y = y0 + i * spacing
            if i % 2 == 0:
                grid.append({"x": x0, "y": y})
                grid.append({"x": x1, "y": y})
            else:
                grid.append({"x": x1, "y": y})
                grid.append({"x": x0, "y": y})

        tasks = []
        t_takeoff = self._task("takeoff", {"altitude": cruise_alt})
        tasks.append(t_takeoff)
        prev = t_takeoff["id"]

        for wp in grid:
            t_cruise = self._task(
                "navigate",
                {"x": wp["x"], "y": wp["y"], "z": cruise_alt},
                depends_on=[prev],
            )
            tasks.append(t_cruise)
            t_descend = self._task(
                "navigate",
                {"x": wp["x"], "y": wp["y"], "z": capture_alt},
                depends_on=[t_cruise["id"]],
            )
            tasks.append(t_descend)
            t_hover = self._task(
                "hover",
                {"seconds": hover_seconds},
                depends_on=[t_descend["id"]],
            )
            tasks.append(t_hover)
            t_climb = self._task(
                "navigate",
                {"x": wp["x"], "y": wp["y"], "z": cruise_alt},
                depends_on=[t_hover["id"]],
            )
            tasks.append(t_climb)
            prev = t_climb["id"]

        t_rtl = self._task("navigate", {"x": 0, "y": 0, "z": cruise_alt}, depends_on=[prev])
        tasks.append(t_rtl)
        t_land = self._task("land", {}, depends_on=[t_rtl["id"]])
        tasks.append(t_land)
        return self._index(tasks)

    def _waypoint_mission(self, waypoints, cruise_alt):
        tasks = []
        t_takeoff = self._task("takeoff", {"altitude": cruise_alt})
        tasks.append(t_takeoff)
        prev = t_takeoff["id"]

        for wp in waypoints:
            t = self._task(
                "navigate",
                {"x": wp["x"], "y": wp["y"], "z": wp.get("z", cruise_alt)},
                depends_on=[prev],
            )
            tasks.append(t)
            prev = t["id"]

        t_rtl = self._task("navigate", {"x": 0, "y": 0, "z": cruise_alt}, depends_on=[prev])
        tasks.append(t_rtl)
        t_land = self._task("land", {}, depends_on=[t_rtl["id"]])
        tasks.append(t_land)
        return self._index(tasks)

    def _plan_response(self, params):
        """
        Plan a governed response mission triggered by a perception event.

        Expected params:
          response_action: observe | follow | warn | contain
          target: {x, y, z}
          standoff_m: float
          loiter_seconds: int
          cruise_alt: float
          approach_heading_deg: float
        """
        target = params.get("target", {"x": 0.0, "y": 0.0, "z": 0.0})
        tx = float(target.get("x", 0.0))
        ty = float(target.get("y", 0.0))
        tz = float(target.get("z", 0.0))
        standoff = float(params.get("standoff_m", 30.0))
        loiter = int(params.get("loiter_seconds", 20))
        cruise_alt = float(params.get("cruise_alt", 25.0))
        heading = float(params.get("approach_heading_deg", 0.0))

        import math as _math
        heading_rad = _math.radians(heading)
        sx = tx + standoff * _math.sin(heading_rad)
        sy = ty + standoff * _math.cos(heading_rad)

        tasks = []
        t_takeoff = self._task("takeoff", {"altitude": cruise_alt})
        tasks.append(t_takeoff)

        t_cruise = self._task(
            "navigate",
            {"x": sx, "y": sy, "z": cruise_alt},
            depends_on=[t_takeoff["id"]],
        )
        tasks.append(t_cruise)

        t_on_station = self._task(
            "navigate",
            {"x": sx, "y": sy, "z": tz if tz > 0 else cruise_alt},
            depends_on=[t_cruise["id"]],
        )
        tasks.append(t_on_station)

        t_loiter = self._task(
            "hover",
            {"seconds": loiter},
            depends_on=[t_on_station["id"]],
        )
        tasks.append(t_loiter)

        t_rtl = self._task(
            "navigate",
            {"x": 0, "y": 0, "z": cruise_alt},
            depends_on=[t_loiter["id"]],
        )
        tasks.append(t_rtl)

        t_land = self._task("land", {}, depends_on=[t_rtl["id"]])
        tasks.append(t_land)

        return self._index(tasks)

    def _plan_custom(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Fallback: if the caller supplies a waypoints list, use patrol-like logic.
        Otherwise a simple takeoff → hover → land.
        """
        if params.get("waypoints"):
            return self._plan_patrol(params)
        tasks = []
        t1 = self._task("takeoff", {"altitude": float(params.get("altitude", 10.0))})
        tasks.append(t1)
        t2 = self._task("hover", {"seconds": int(params.get("hover_seconds", 5))}, depends_on=[t1["id"]])
        tasks.append(t2)
        t3 = self._task("land", {}, depends_on=[t2["id"]])
        tasks.append(t3)
        return self._index(tasks)

    # ---------- helpers ----------

    def _task(self, task_type: str, parameters: Dict[str, Any],
              depends_on: List[str] = None) -> Dict[str, Any]:
        return {
            "id": str(uuid.uuid4()),
            "task_type": task_type,
            "parameters": parameters,
            "depends_on": depends_on or [],
        }

    def _index(self, tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        for i, t in enumerate(tasks):
            t["order_index"] = i
        return tasks
