"""
Fleet task allocation.

Pure, testable. Given a task plan and a fleet of vehicles (with telemetry
and capabilities), assign each task to the best-suited vehicle.

Scoring components (all normalized to 0..1):
  capability  — hard filter: vehicle must support the mission type
  proximity   — closer vehicle scores higher
  battery     — vehicle that can comfortably complete the task scores higher
  load        — under-utilized vehicles score higher (avoids one vehicle
                doing all the work)

Default weights (sum = 1.0):
  proximity: 0.45
  battery:   0.35
  load:      0.20
"""

import math
from typing import Dict, Any, List, Optional

from src.capability.profile import CapabilityProfile
from src.capability.translator import command_translator, TranslationError


class AllocationService:
    # Default weights
    W_PROXIMITY = 0.45
    W_BATTERY = 0.35
    W_LOAD = 0.20

    # Reference scales
    PROXIMITY_MAX_M = 800.0        # tasks further than this score 0
    BATTERY_MIN_RESERVE_PCT = 15.0 # below this, hard reject
    ENERGY_WH_PER_M_HORIZ = 0.05
    ENERGY_WH_PER_M_CLIMB = 0.12
    HOVER_WH_PER_SEC = 0.02

    def __init__(self):
        pass

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def allocate(
        self,
        plan: List[Dict[str, Any]],
        vehicles: List[Dict[str, Any]],
        mission_type: str,
        constraints: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Assign tasks to vehicles.

        Args:
            plan: list of task defs (id, task_type, parameters, order_index)
            vehicles: list of dicts with keys:
                id, position (dict x/y/z), battery (pct), capabilities (dict),
                status (str)
            mission_type: e.g. "search", "patrol"
            constraints: optional, may include "battery_capacity_wh"

        Returns:
            {
              "assignments": { vehicle_id: [task_defs] },
              "scores": { task_id: { vehicle_id: score } },
              "unassigned": [ task_ids ],
              "rejected": [ {"task_id":..., "reason":...} ],
            }
        """
        # Filter to healthy vehicles with matching capability
        eligible = []
        rejected_vehicles = []
        for v in vehicles:
            status = v.get("status", "idle")
            if status in ("failed",):
                rejected_vehicles.append({"vehicle_id": v["id"], "reason": "status=failed"})
                continue
            caps = v.get("capabilities") or {}
            mtypes = caps.get("mission_types")
            if mtypes and mission_type not in mtypes:
                rejected_vehicles.append({
                    "vehicle_id": v["id"],
                    "reason": f"capability mismatch (supports {mtypes})",
                })
                continue
            battery = float(v.get("battery", 100.0))
            if battery < self.BATTERY_MIN_RESERVE_PCT:
                rejected_vehicles.append({
                    "vehicle_id": v["id"],
                    "reason": f"battery {battery:.1f}% below reserve",
                })
                continue
            eligible.append(v)

        if not eligible:
            return {
                "assignments": {},
                "scores": {},
                "unassigned": [t["id"] for t in plan],
                "rejected": rejected_vehicles,
            }

        # Track running state per vehicle
        state: Dict[str, Dict[str, Any]] = {}
        for v in eligible:
            pos = v.get("position", {}) or {}
            state[v["id"]] = {
                "x": float(pos.get("x", 0.0)),
                "y": float(pos.get("y", 0.0)),
                "z": float(pos.get("z", 0.0)),
                "battery": float(v.get("battery", 100.0)),
                "capacity_wh": float((v.get("capabilities") or {}).get(
                    "battery_capacity_wh",
                    (constraints or {}).get("battery_capacity_wh", 100.0),
                )),
                "task_count": 0,
                "vehicle": v,
            }

        assignments: Dict[str, List[Dict[str, Any]]] = {vid: [] for vid in state}
        scores: Dict[str, Dict[str, float]] = {}
        unassigned: List[str] = []

        # Sort plan by order_index so we respect dependency order
        ordered = sorted(plan, key=lambda t: t.get("order_index", 0))

        for task in ordered:
            best_vid = None
            best_score = -1.0
            task_id = task["id"]
            scores[task_id] = {}

            for vid, s in state.items():
                score = self._score(task, s)
                scores[task_id][vid] = round(score, 3)
                if score > best_score:
                    best_score = score
                    best_vid = vid

            if best_vid is None or best_score <= 0.0:
                unassigned.append(task_id)
                continue

            assignments[best_vid].append(task)
            # Advance the vehicle's projected state
            self._advance(state[best_vid], task)

        return {
            "assignments": assignments,
            "scores": scores,
            "unassigned": unassigned,
            "rejected": rejected_vehicles,
        }

    # ------------------------------------------------------------------
    # Scoring
    # ------------------------------------------------------------------
    def _score(self, task: Dict[str, Any], s: Dict[str, Any]) -> float:
        """Score a task against a vehicle's current projected state. Higher = better."""
        ttype = task.get("task_type")
        params = task.get("parameters", {}) or {}

        # Capability gate: if the task is not translatable for this
        # vehicle class, hard-reject with score 0.
        raw_cap = (s.get("vehicle") or {}).get("capabilities") or {}
        try:
            profile = CapabilityProfile.from_dict(raw_cap)
            command_translator.translate(task, profile)
        except TranslationError:
            return 0.0
        except Exception:
            # If the capability profile is malformed, do not hard-reject;
            # fall through to the normal scoring.
            pass

        # Takeoff/land have no positional target — treat as cheap, always eligible
        if ttype in ("takeoff", "land"):
            # Prefer vehicles with more load remaining (spread the takeoffs)
            return self.W_LOAD * (1.0 / (1.0 + s["task_count"]))

        # Target position for proximity / battery
        if ttype == "navigate":
            tx = float(params.get("x", s["x"]))
            ty = float(params.get("y", s["y"]))
            tz = float(params.get("z", s["z"]))
        elif ttype == "hover":
            tx, ty, tz = s["x"], s["y"], s["z"]
        else:
            tx, ty, tz = s["x"], s["y"], s["z"]

        # --- Proximity ---
        dist = math.sqrt((tx - s["x"]) ** 2 + (ty - s["y"]) ** 2)
        proximity = max(0.0, 1.0 - dist / self.PROXIMITY_MAX_M)

        # --- Battery feasibility ---
        energy_wh = self._estimate_energy(s, task)
        capacity = max(s["capacity_wh"], 1.0)
        battery_pct_needed = (energy_wh / capacity) * 100.0
        remaining_after = s["battery"] - battery_pct_needed

        if remaining_after < self.BATTERY_MIN_RESERVE_PCT:
            # Not feasible — hard reject
            return 0.0

        battery_score = min(1.0, remaining_after / 100.0)

        # --- Load balance ---
        load = 1.0 / (1.0 + s["task_count"])

        # --- Weighted sum ---
        return (
            self.W_PROXIMITY * proximity
            + self.W_BATTERY * battery_score
            + self.W_LOAD * load
        )

    def _estimate_energy(self, s: Dict[str, Any], task: Dict[str, Any]) -> float:
        """Wh required for the vehicle to reach and execute this task."""
        ttype = task.get("task_type")
        params = task.get("parameters", {}) or {}

        if ttype == "takeoff":
            return 3.0 * self.ENERGY_WH_PER_M_CLIMB
        if ttype == "navigate":
            tx = float(params.get("x", s["x"]))
            ty = float(params.get("y", s["y"]))
            tz = float(params.get("z", s["z"]))
            horiz = math.sqrt((tx - s["x"]) ** 2 + (ty - s["y"]) ** 2)
            vert = abs(tz - s["z"])
            return horiz * self.ENERGY_WH_PER_M_HORIZ + vert * self.ENERGY_WH_PER_M_CLIMB
        if ttype == "hover":
            return float(params.get("seconds", 5)) * self.HOVER_WH_PER_SEC
        if ttype == "land":
            return abs(s["z"]) * self.ENERGY_WH_PER_M_CLIMB
        return 0.0

    def _advance(self, s: Dict[str, Any], task: Dict[str, Any]):
        """Update the vehicle's projected state after executing the task."""
        ttype = task.get("task_type")
        params = task.get("parameters", {}) or {}

        s["task_count"] += 1
        energy = self._estimate_energy(s, task)
        capacity = max(s["capacity_wh"], 1.0)
        s["battery"] = max(0.0, s["battery"] - (energy / capacity) * 100.0)

        if ttype == "takeoff":
            s["z"] = float(params.get("altitude", 10.0))
        elif ttype == "navigate":
            s["x"] = float(params.get("x", s["x"]))
            s["y"] = float(params.get("y", s["y"]))
            s["z"] = float(params.get("z", s["z"]))
        elif ttype == "land":
            s["z"] = 0.0


allocation_service = AllocationService()
