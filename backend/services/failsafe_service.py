"""
Fail-safe evaluation.

Pure functions. No side effects. Fully testable.

The MCE calls `evaluate()` on every telemetry poll. It returns a decision:
  { "action": "none" | "rtl" | "land" | "abort",
    "reason": str,
    "severity": "info" | "warning" | "critical",
    "triggered_by": str }

The MCE then translates the action to the appropriate vehicle command.
"""

from typing import Dict, Any, Optional


class FailSafeService:
    def __init__(self):
        pass

    def evaluate(
        self,
        telemetry: Dict[str, Any],
        constraints: Dict[str, Any],
        mission_state: str = "executing",
    ) -> Dict[str, Any]:
        """
        Evaluate fail-safe conditions against the current telemetry.

        Thresholds (all optional, with defaults):
          battery_critical_pct   (default 15.0)
          battery_warning_pct    (default 25.0)
          geofence_margin_m      (default 5.0)
          max_altitude_hard_m    (default 150.0)
        """
        # ---------- Vehicle failure ----------
        if not telemetry.get("motor_ok", True):
            return {
                "action": "abort",
                "reason": "Motor failure reported by vehicle",
                "severity": "critical",
                "triggered_by": "motor_ok",
            }

        status = telemetry.get("status", "")
        if status == "failed":
            return {
                "action": "abort",
                "reason": f"Vehicle status is '{status}'",
                "severity": "critical",
                "triggered_by": "status",
            }

        # ---------- Battery ----------
        battery = float(telemetry.get("battery", 100.0))
        critical_pct = float(constraints.get("battery_critical_pct", 15.0))
        warning_pct = float(constraints.get("battery_warning_pct", 25.0))

        if battery < critical_pct:
            return {
                "action": "rtl",
                "reason": f"Battery {battery:.1f}% below critical threshold {critical_pct:.1f}%",
                "severity": "critical",
                "triggered_by": "battery",
            }

        # ---------- Geofence ----------
        # Only enforce if a geofence is defined. Local NED frame; we treat the
        # vehicle's home as the origin (0,0).
        geofence = constraints.get("geofence")
        margin = float(constraints.get("geofence_margin_m", 5.0))
        if geofence:
            pos = telemetry.get("position", {})
            x = float(pos.get("x", 0.0))
            y = float(pos.get("y", 0.0))
            min_x = geofence.get("min_x")
            max_x = geofence.get("max_x")
            min_y = geofence.get("min_y")
            max_y = geofence.get("max_y")

            violated = None
            if min_x is not None and x < min_x - margin:
                violated = f"x={x:.1f} below min_x={min_x:.1f} (margin {margin})"
            elif max_x is not None and x > max_x + margin:
                violated = f"x={x:.1f} above max_x={max_x:.1f} (margin {margin})"
            elif min_y is not None and y < min_y - margin:
                violated = f"y={y:.1f} below min_y={min_y:.1f} (margin {margin})"
            elif max_y is not None and y > max_y + margin:
                violated = f"y={y:.1f} above max_y={max_y:.1f} (margin {margin})"

            if violated:
                return {
                    "action": "land",
                    "reason": f"Geofence breach: {violated}",
                    "severity": "critical",
                    "triggered_by": "geofence",
                }

        # ---------- Altitude hard ceiling ----------
        max_alt_hard = float(constraints.get("max_altitude_hard_m", 150.0))
        pos = telemetry.get("position", {})
        alt = float(pos.get("z", 0.0))
        if alt > max_alt_hard:
            return {
                "action": "land",
                "reason": f"Altitude {alt:.1f}m above hard ceiling {max_alt_hard:.1f}m",
                "severity": "critical",
                "triggered_by": "altitude_hard",
            }

        # ---------- Warning conditions (do not trigger fail-safe) ----------
        # Warn if battery is between the critical and warning thresholds,
        # i.e. it has dropped below the soft threshold but not yet hit critical.
        warnings = []
        if critical_pct <= battery < warning_pct:
            warnings.append(
                f"Battery {battery:.1f}% below warning threshold {warning_pct:.1f}%"
            )

        if warnings:
            return {
                "action": "none",
                "reason": "; ".join(warnings),
                "severity": "warning",
                "triggered_by": "battery_warning",
            }

        return {
            "action": "none",
            "reason": "All thresholds nominal",
            "severity": "info",
            "triggered_by": None,
        }


failsafe_service = FailSafeService()
