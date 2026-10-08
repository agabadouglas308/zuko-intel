"""
UnderstandingService — classifies a PerceptionEvent into a ThreatAssessment.

Pure, deterministic, rule-based. No LLM in the critical path. Every
decision is explained via a list of reasons and contributes an additive
score that maps to a threat level.

Inputs:
    - the PerceptionEvent (as a dict or ORM object)
    - an optional context dict with environmental information:
        {
            "is_daylight": bool,
            "site_zone": "perimeter" | "restricted" | "public" | ...,
            "baseline_speed_mps": float,   # expected speed for this class/site
            "repeat_offender": bool,
            "patrol_window_active": bool,
        }

Outputs:
    {
      "threat_level": "benign" | "unknown" | "suspicious" | "hostile",
      "threat_score": float,
      "reasons": [str, ...],
      "requires_operator_attention": bool,
    }
"""

from typing import Any, Dict, List, Optional, Union


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

LEVEL_BENIGN = "benign"
LEVEL_UNKNOWN = "unknown"
LEVEL_SUSPICIOUS = "suspicious"
LEVEL_HOSTILE = "hostile"

THRESHOLDS = [
    (0.80, LEVEL_HOSTILE),
    (0.50, LEVEL_SUSPICIOUS),
    (0.25, LEVEL_UNKNOWN),
    (0.00, LEVEL_BENIGN),
]

# Base contributions — each rule adds (or subtracts) to the score.
# These can be tuned without changing code logic.
WEIGHTS = {
    "low_confidence": -0.20,
    "high_confidence": 0.10,

    "night_time": 0.15,
    "outside_patrol_window": 0.10,

    "class_person": 0.10,
    "class_vehicle": 0.05,
    "class_drone": 0.25,
    "class_unknown": 0.15,

    "in_restricted_zone": 0.30,
    "in_perimeter_zone": 0.15,

    "fast_approach": 0.15,
    "unusual_heading": 0.05,

    "repeat_offender": 0.20,
    "known_patrol": -0.25,
}


class UnderstandingServiceError(Exception):
    pass


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

class UnderstandingService:
    def assess(
        self,
        event: Union[Dict[str, Any], Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Classify an event. Accepts either a dict or an ORM object with the
        same field names.
        """
        ev = self._normalize(event)
        ctx = context or {}

        reasons: List[str] = []
        score = 0.0

        # ---- Confidence ----
        conf = float(ev.get("confidence", 0.5))
        if conf < 0.5:
            score += WEIGHTS["low_confidence"]
            reasons.append(
                f"Low detection confidence ({conf:.2f}) — score reduced"
            )
        elif conf >= 0.85:
            score += WEIGHTS["high_confidence"]
            reasons.append(
                f"High detection confidence ({conf:.2f})"
            )

        # ---- Object class ----
        obj_class = (ev.get("object_class") or "unknown").lower()
        if obj_class == "person":
            score += WEIGHTS["class_person"]
            reasons.append("Object class: person")
        elif obj_class == "vehicle":
            score += WEIGHTS["class_vehicle"]
            reasons.append("Object class: vehicle")
        elif obj_class in ("drone", "uav"):
            score += WEIGHTS["class_drone"]
            reasons.append("Object class: drone/UAV")
        else:
            score += WEIGHTS["class_unknown"]
            reasons.append(f"Unknown object class: {obj_class}")

        # ---- Time of day ----
        # is_daylight: only apply the penalty when explicitly False
        if ctx.get("is_daylight") is False:
            score += WEIGHTS["night_time"]
            reasons.append("Night time — extra scrutiny")

        # ---- Patrol window ----
        # patrol_window_active: only apply when explicitly False
        if ctx.get("patrol_window_active") is False:
            score += WEIGHTS["outside_patrol_window"]
            reasons.append("Outside the expected patrol window")

        # ---- Zone ----
        zone = (ctx.get("site_zone") or "").lower()
        if zone == "restricted":
            score += WEIGHTS["in_restricted_zone"]
            reasons.append("Inside a restricted zone")
        elif zone == "perimeter":
            score += WEIGHTS["in_perimeter_zone"]
            reasons.append("Inside the perimeter zone")

        # ---- Speed ----
        speed = ev.get("speed_mps")
        baseline = ctx.get("baseline_speed_mps")
        if speed is not None and baseline is not None and baseline > 0:
            if float(speed) > float(baseline) * 1.5:
                score += WEIGHTS["fast_approach"]
                reasons.append(
                    f"Speed {speed:.1f} m/s above baseline {baseline:.1f} m/s"
                )

        # ---- Repeat offender ----
        # Accept True, 1, "true" — anything truthy from JSON
        if bool(ctx.get("repeat_offender")):
            score += WEIGHTS["repeat_offender"]
            reasons.append("Repeat offender pattern")

        # ---- Known friendly signature (patrol, scheduled delivery) ----
        if bool(ctx.get("known_patrol")):
            score += WEIGHTS["known_patrol"]
            reasons.append("Matches a known patrol signature — score reduced")

        # ---- Clamp and classify ----
        score = max(0.0, min(1.0, score))
        level = self._level_for(score)

        return {
            "threat_level": level,
            "threat_score": round(score, 3),
            "reasons": reasons,
            "requires_operator_attention": level in (LEVEL_SUSPICIOUS, LEVEL_HOSTILE),
        }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _level_for(self, score: float) -> str:
        for threshold, level in THRESHOLDS:
            if score >= threshold:
                return level
        return LEVEL_BENIGN

    def _normalize(self, event: Union[Dict[str, Any], Any]) -> Dict[str, Any]:
        """Accept dicts or ORM objects and return a canonical dict."""
        if isinstance(event, dict):
            return event
        # Assume ORM-like
        return {
            "id": getattr(event, "id", None),
            "object_class": getattr(event, "object_class", None),
            "confidence": getattr(event, "confidence", 0.5),
            "local_x": getattr(event, "local_x", None),
            "local_y": getattr(event, "local_y", None),
            "local_z": getattr(event, "local_z", None),
            "lat": getattr(event, "lat", None),
            "lng": getattr(event, "lng", None),
            "speed_mps": getattr(event, "speed_mps", None),
            "heading_deg": getattr(event, "heading_deg", None),
            "sensor_type": getattr(event, "sensor_type", None),
            "sensor_id": getattr(event, "sensor_id", None),
        }


understanding_service = UnderstandingService()
