"""
DeconflictionEngine — detects spatial and temporal conflicts between
vehicles executing a shared mission.

Given a set of per-vehicle plans (each task has a position and a
duration), the engine produces a list of Conflicts. A conflict means
two vehicles will be within `min_separation_m` of each other during an
overlapping time window — a potential collision, or an unintended
convergence of effectors.

Algorithm:
  1. Flatten all plans into a list of (vehicle_id, task, t_start, t_end, pos).
  2. Sort by t_start.
  3. Sweep: for each task, check subsequent tasks whose t_start < t_end
     of the current one. If positions are within min_separation, record.

This is O(N log N + K) where K is the number of temporal overlaps.
For realistic mission sizes (< 1000 tasks) this is instant.

This module is pure. No I/O. No MCE knowledge. Testable in isolation.
"""
import math
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------

@dataclass
class TimedTask:
    vehicle_id: str
    task_id: str
    task_type: str
    x: float
    y: float
    z: float
    t_start: float
    t_end: float
    radius_m: float = 5.0    # safety bubble around the vehicle


@dataclass
class Conflict:
    kind: str                 # "spatial" | "effector_envelope"
    vehicle_a: str
    vehicle_b: str
    task_a_id: str
    task_b_id: str
    t_start: float
    t_end: float
    distance_m: float
    severity: str             # "warning" | "critical"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class DeconflictionEngine:
    # Tasks that are co-located by design (all vehicles share home) and
    # should not trigger spatial conflicts. They're transition moments,
    # not free-flight states.
    SKIP_TYPES = {"takeoff", "land"}

    def __init__(
        self,
        min_separation_m: float = 10.0,
        critical_separation_m: float = 5.0,
        effector_envelope_m: float = 50.0,
    ):
        self.min_separation_m = min_separation_m
        self.critical_separation_m = critical_separation_m
        self.effector_envelope_m = effector_envelope_m

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def check_plans(
        self,
        plans_by_vehicle: Dict[str, List[Dict[str, Any]]],
        vehicle_profiles: Optional[Dict[str, Any]] = None,
        cruise_speed_mps: float = 8.0,
        hover_seconds_default: float = 0.0,
    ) -> List[Conflict]:
        """
        plans_by_vehicle:
            { vehicle_id: [task_dict, ...] }

        A task_dict is the same shape the MCE uses:
            {"task_type": "navigate", "parameters": {"x":..., "y":..., "z":...}, "order_index": 0}

        Returns a list of Conflicts. Empty list = deconflicted.
        """
        timed = self._timeline(plans_by_vehicle, cruise_speed_mps, hover_seconds_default)

        # Sort by t_start
        timed.sort(key=lambda t: t.t_start)

        conflicts: List[Conflict] = []
        n = len(timed)

        for i in range(n):
            a = timed[i]
            # Skip co-located transition tasks (takeoff, land) — they
            # intentionally start from a shared home position.
            if a.task_type in self.SKIP_TYPES:
                continue
            for j in range(i + 1, n):
                b = timed[j]

                # If b starts after a ends, no temporal overlap. Since
                # sorted by t_start, we can break once b.t_start >= a.t_end.
                if b.t_start >= a.t_end:
                    break

                # Same vehicle? Skip.
                if a.vehicle_id == b.vehicle_id:
                    continue

                # Same skip rule for the pair partner.
                if b.task_type in self.SKIP_TYPES:
                    continue

                # Spatial distance
                dist = self._dist(a, b)

                # Effector envelope is larger than safety bubble
                kind, threshold, severity = self._classify(a, b, dist)

                if dist < threshold:
                    conflicts.append(Conflict(
                        kind=kind,
                        vehicle_a=a.vehicle_id,
                        vehicle_b=b.vehicle_id,
                        task_a_id=a.task_id,
                        task_b_id=b.task_id,
                        t_start=max(a.t_start, b.t_start),
                        t_end=min(a.t_end, b.t_end),
                        distance_m=round(dist, 2),
                        severity=severity,
                    ))

        return conflicts

    # ------------------------------------------------------------------
    # Timeline building
    # ------------------------------------------------------------------
    def _timeline(
        self,
        plans_by_vehicle: Dict[str, List[Dict[str, Any]]],
        cruise_speed_mps: float,
        hover_seconds_default: float,
    ) -> List[TimedTask]:
        timed: List[TimedTask] = []
        for vid, plan in plans_by_vehicle.items():
            t = 0.0
            last_pos: Tuple[float, float, float] = (0.0, 0.0, 0.0)
            for task in plan:
                tt = str(task.get("task_type", "")).lower()
                params = task.get("parameters", {}) or {}

                if tt == "takeoff":
                    z = float(params.get("altitude", 10.0))
                    pos = (0.0, 0.0, z)
                    dur = z / 3.0 if z > 0 else 0.5
                elif tt == "navigate":
                    x = float(params.get("x", 0.0))
                    y = float(params.get("y", 0.0))
                    z = float(params.get("z", 10.0))
                    pos = (x, y, z)
                    dist = self._dist_xyz(pos, last_pos)
                    dur = dist / max(cruise_speed_mps, 0.1)
                elif tt == "hover":
                    pos = last_pos
                    dur = float(params.get("seconds", hover_seconds_default or 5))
                elif tt == "land":
                    pos = (last_pos[0], last_pos[1], 0.0)
                    dur = last_pos[2] / 3.0 if last_pos[2] > 0 else 0.5
                elif tt in ("rf_jam", "gnss_spoof", "laser_dazzle", "hpm",
                            "net_capture", "non_kinetic_intercept",
                            "kinetic_intercept"):
                    pos = last_pos
                    dur = float(params.get("duration_s", 15))
                else:
                    pos = last_pos
                    dur = 1.0

                t_start = t
                t_end = t + dur
                timed.append(TimedTask(
                    vehicle_id=vid,
                    task_id=str(task.get("id") or f"{vid}:{task.get('order_index', 0)}"),
                    task_type=tt,
                    x=pos[0], y=pos[1], z=pos[2],
                    t_start=t_start,
                    t_end=t_end,
                    radius_m=5.0,
                ))
                t = t_end
                last_pos = pos
        return timed

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _dist(a: TimedTask, b: TimedTask) -> float:
        return DeconflictionEngine._dist_xyz((a.x, a.y, a.z), (b.x, b.y, b.z))

    @staticmethod
    def _dist_xyz(a: Tuple[float, float, float],
                  b: Tuple[float, float, float]) -> float:
        return math.sqrt(
            (a[0] - b[0]) ** 2 +
            (a[1] - b[1]) ** 2 +
            (a[2] - b[2]) ** 2
        )

    def _classify(self, a: TimedTask, b: TimedTask, dist: float):
        """
        Return (kind, threshold, severity).
        Effector tasks have a larger envelope.
        """
        effector_types = {
            "rf_jam", "gnss_spoof", "laser_dazzle", "hpm",
            "net_capture", "non_kinetic_intercept", "kinetic_intercept",
        }
        is_effector = a.task_type in effector_types or b.task_type in effector_types

        if is_effector:
            return ("effector_envelope", self.effector_envelope_m, "critical")

        # Spatial
        if dist < self.critical_separation_m:
            return ("spatial", self.critical_separation_m, "critical")
        if dist < self.min_separation_m:
            return ("spatial", self.min_separation_m, "warning")
        return ("spatial", self.min_separation_m, "warning")

    # ------------------------------------------------------------------
    # Convenience summary for the mission event log
    # ------------------------------------------------------------------
    @staticmethod
    def summarise(conflicts: List[Conflict]) -> Dict[str, Any]:
        if not conflicts:
            return {"count": 0, "critical": 0, "warning": 0, "items": []}
        critical = sum(1 for c in conflicts if c.severity == "critical")
        warning = sum(1 for c in conflicts if c.severity == "warning")
        return {
            "count": len(conflicts),
            "critical": critical,
            "warning": warning,
            "items": [c.to_dict() for c in conflicts],
        }
