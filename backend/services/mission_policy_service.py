"""
Mission policy service.

Decides whether a mission requires human approval, and how risky it is.

Rules (all configurable via .env if needed later):
  LOW RISK  — short, contained, no failure modes → auto-approve
  MEDIUM    — normal operational missions → standard approval
  HIGH      — long flight, large area, close to airports → approver + admin

The service is deterministic. Given the same mission + constraints, it always
returns the same evaluation.
"""

import logging
from typing import Dict, Any, List

logger = logging.getLogger("mission.policy")


class MissionPolicyService:
    # Thresholds
    LOW_MAX_TASKS = 3                # takeoff + short nav + land
    MEDIUM_MAX_TASKS = 12
    LOW_MAX_AREA_M = 500             # 500m span
    HIGH_MIN_DURATION_S = 180        # missions estimated >3 min are higher risk
    HIGH_AIRPORT_PROXIMITY_KM = 3.0  # within 3 km of an airport → high risk

    # Roles authorized per risk level. High risk requires a distinct
    # approver (the requester can never approve their own mission); it
    # does not require a second admin, so the approver role is usable.
    APPROVERS_BY_RISK = {
        "low": ["admin", "approver"],
        "medium": ["admin", "approver"],
        "high": ["admin", "approver"],
    }

    def evaluate(
        self,
        mission_type: str,
        plan: List[Dict[str, Any]],
        constraints: Dict[str, Any],
        vehicle_telemetry: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """
        Returns:
          {
            "requires_approval": bool,
            "risk_level": "low" | "medium" | "high",
            "reasons": [str],
            "approver_roles": [str],
            "estimated_duration_s": float,
          }
        """
        reasons: List[str] = []

        # ---- 1. Task count ----
        task_count = len(plan)

        # ---- 2. Estimated duration ----
        duration = self._estimate_duration(plan)

        # ---- 3. Area span ----
        span = self._area_span(plan)

        # ---- 4. Airspace proximity (if constraints has airports) ----
        airspace = constraints.get("airspace") or {}
        airports = airspace.get("airports") or []
        min_airport_km = None
        if airports:
            try:
                min_airport_km = min(float(a.get("distance_km", 9999)) for a in airports)
            except Exception:
                min_airport_km = None

        # ---- 5. Restricted zone conflicts (already caught by PCS, but we
        #         treat proximity-to-restricted-zone as elevated risk) ----
        zones = airspace.get("restricted_zones") or []
        zones_nearby = len(zones)

        # ---- Classify ----
        risk_level = "medium"  # default

        is_low = (
            task_count <= self.LOW_MAX_TASKS
            and span <= self.LOW_MAX_AREA_M
            and duration <= 60
        )
        is_high = (
            task_count > self.MEDIUM_MAX_TASKS
            or duration > self.HIGH_MIN_DURATION_S
            or (min_airport_km is not None and min_airport_km < self.HIGH_AIRPORT_PROXIMITY_KM)
            or zones_nearby > 0
            or mission_type == "deliver"   # payload missions are inherently higher risk
        )

        if is_high:
            risk_level = "high"
            if duration > self.HIGH_MIN_DURATION_S:
                reasons.append(f"Estimated duration {duration:.0f}s > {self.HIGH_MIN_DURATION_S}s")
            if task_count > self.MEDIUM_MAX_TASKS:
                reasons.append(f"Task count {task_count} > {self.MEDIUM_MAX_TASKS}")
            if min_airport_km is not None and min_airport_km < self.HIGH_AIRPORT_PROXIMITY_KM:
                reasons.append(f"Nearest airport only {min_airport_km:.1f} km away")
            if zones_nearby > 0:
                reasons.append(f"{zones_nearby} restricted zone(s) in consideration")
            if mission_type == "deliver":
                reasons.append("Delivery missions carry payload risk")
        elif is_low:
            risk_level = "low"
            reasons.append("Short, contained mission — auto-approve eligible")
        else:
            reasons.append("Standard operational mission")

        # ---- Decision ----
        # Low-risk missions can bypass approval entirely.
        # Set BYPASS_LOW_RISK_APPROVAL=1 in .env to enable this.
        import os
        bypass_low = os.getenv("BYPASS_LOW_RISK_APPROVAL", "0").lower() in ("1", "true", "yes")
        requires_approval = not (risk_level == "low" and bypass_low)

        return {
            "requires_approval": requires_approval,
            "risk_level": risk_level,
            "reasons": reasons,
            "approver_roles": self.APPROVERS_BY_RISK.get(risk_level, ["admin", "approver"]),
            "estimated_duration_s": round(duration, 1),
            "task_count": task_count,
            "area_span_m": round(span, 1),
            "min_airport_km": round(min_airport_km, 2) if min_airport_km is not None else None,
        }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _estimate_duration(self, plan: List[Dict[str, Any]]) -> float:
        """Rough estimation: 1s per meter at cruise, 3s per vertical meter."""
        total = 0.0
        prev_x = prev_y = prev_z = 0.0
        for t in plan:
            p = t.get("parameters", {}) or {}
            ttype = t.get("task_type")
            if ttype == "takeoff":
                total += 3.0
                prev_z = float(p.get("altitude", 10))
            elif ttype == "navigate":
                tx = float(p.get("x", prev_x))
                ty = float(p.get("y", prev_y))
                tz = float(p.get("z", prev_z))
                import math
                horiz = math.hypot(tx - prev_x, ty - prev_y)
                vert = abs(tz - prev_z)
                total += horiz * 0.7 + vert * 3.0
                prev_x, prev_y, prev_z = tx, ty, tz
            elif ttype == "hover":
                total += float(p.get("seconds", 5))
            elif ttype == "land":
                total += prev_z * 3.0
        return total

    def _area_span(self, plan: List[Dict[str, Any]]) -> float:
        xs, ys = [], []
        for t in plan:
            p = t.get("parameters", {}) or {}
            if "x" in p and "y" in p:
                xs.append(float(p["x"]))
                ys.append(float(p["y"]))
        if not xs or not ys:
            return 0.0
        return max(max(xs) - min(xs), max(ys) - min(ys))


mission_policy_service = MissionPolicyService()
