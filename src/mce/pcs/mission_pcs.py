"""
Mission-level Predictive Constraint Solver.

Validates a mission plan against:
  - Static constraints (geofence, max altitude, battery reserve)
  - Dynamic constraints (current battery, current position, vehicle health)
  - Estimated energy for the full task graph

Runs pre-flight (before approval) and in-flight (every tick).
"""

import math
from typing import Dict, Any, List, Optional

from src.capability.translator import command_translator, TranslationError


# Task types that dispatch an effector. The PCS validates these
# against the vehicle's declared EffectorProfile(s) and the mission's
# authorization tier.
EFFECTOR_TASK_TYPES = {
    "rf_jam",
    "gnss_spoof",
    "protocol_takeover",
    "laser_dazzle",
    "hpm",
    "net_capture",
    "non_kinetic_intercept",
    "kinetic_intercept",
    "warn_acoustic",
    "warn_visual",
}


class MissionPCS:
    # Conservative energy model: Wh per meter of horizontal travel,
    # and Wh per meter of vertical climb. Tuned for a light quadcopter.
    WH_PER_METER_HORIZ = 0.05
    WH_PER_METER_CLIMB = 0.12
    HOVER_WH_PER_SEC = 0.02

    def __init__(self):
        pass

    # ------------------------------------------------------------------
    # Pre-flight validation
    # ------------------------------------------------------------------
    def validate_plan(
        self,
        plan: List[Dict[str, Any]],
        constraints: Dict[str, Any],
        vehicle_telemetry: Dict[str, Any],
        capability_profile: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Validate a full task plan before execution.

        Returns:
            {
              "valid": bool,
              "violations": [str, ...],
              "warnings": [str, ...],
              "estimated_energy_wh": float,
              "battery_margin_pct": float,
            }
        """
        violations: List[str] = []
        warnings: List[str] = []

        max_alt = float(constraints.get("max_altitude", 120.0))
        geofence = constraints.get("geofence")  # {"min_x":..,"max_x":..,"min_y":..,"max_y":..}
        min_battery_pct = float(constraints.get("min_battery_reserve_pct", 20.0))

        # Current vehicle state
        battery_pct = float(vehicle_telemetry.get("battery", 100.0))
        home = vehicle_telemetry.get("home", [0.0, 0.0, 0.0])

        # 1. Static altitude check on every navigate/hover task
        for task in plan:
            params = task.get("parameters", {}) or {}
            z = params.get("z")
            if z is not None and float(z) > max_alt:
                violations.append(
                    f"Task {task['order_index']} ({task['task_type']}) altitude {z} exceeds max {max_alt}"
                )

            # 2. Geofence check
            if geofence:
                x = params.get("x")
                y = params.get("y")
                if x is not None and (x < geofence["min_x"] or x > geofence["max_x"]):
                    violations.append(
                        f"Task {task['order_index']} x={x} outside geofence "
                        f"[{geofence['min_x']}, {geofence['max_x']}]"
                    )
                if y is not None and (y < geofence["min_y"] or y > geofence["max_y"]):
                    violations.append(
                        f"Task {task['order_index']} y={y} outside geofence "
                        f"[{geofence['min_y']}, {geofence['max_y']}]"
                    )

        # 3. Energy estimation for the whole plan
        energy_wh = self._estimate_energy(plan, home)
        # Resolve the vehicle's battery capacity, in priority order:
        #   1. constraints["battery_capacity_wh"] (explicit caller override)
        #   2. capability_profile.battery_capacity_wh (the actual vehicle)
        #   3. 100 Wh (last-resort fallback, for tests without a profile)
        capacity_wh = float(constraints.get("battery_capacity_wh", 0.0))
        if capacity_wh <= 0.0 and capability_profile is not None:
            try:
                capacity_wh = float(capability_profile.battery_capacity_wh)
            except (AttributeError, TypeError, ValueError):
                capacity_wh = 0.0
        if capacity_wh <= 0.0:
            capacity_wh = 100.0
        energy_pct = (energy_wh / capacity_wh) * 100.0
        margin_pct = battery_pct - energy_pct

        available_wh = battery_pct * capacity_wh / 100.0
        if margin_pct < 0:
            violations.append(
                f"Insufficient battery: plan needs {energy_wh:.1f} Wh "
                f"({energy_pct:.1f}% of the vehicle's {capacity_wh:.0f} Wh battery) "
                f"but the vehicle has only {available_wh:.1f} Wh ({battery_pct:.1f}%). "
                f"Either reduce the mission size or use a vehicle with more "
                f"battery capacity."
            )
        elif margin_pct < min_battery_pct:
            warnings.append(
                f"Low battery margin: {margin_pct:.1f}% remaining "
                f"(reserve {min_battery_pct}% required)"
            )

        # 4. Vehicle health checks
        if not vehicle_telemetry.get("gps_ok", True):
            violations.append("Vehicle GPS is not healthy")
        if not vehicle_telemetry.get("motor_ok", True):
            violations.append("Vehicle motor system is not healthy")

        # 5. Weather constraints (if provided)
        weather = constraints.get("weather")
        if weather:
            wind = float(weather.get("wind_speed_mps", 0.0))
            vis = float(weather.get("visibility_m", 10000.0))
            max_wind = float(constraints.get("max_wind_speed_mps", 12.0))
            min_vis = float(constraints.get("min_visibility_m", 1000.0))

            if wind > max_wind:
                violations.append(
                    f"Wind {wind:.1f} m/s exceeds max {max_wind:.1f} m/s"
                )
            elif wind > max_wind * 0.75:
                warnings.append(
                    f"Wind {wind:.1f} m/s near limit ({max_wind:.1f} m/s)"
                )
            if vis < min_vis:
                violations.append(
                    f"Visibility {vis:.0f} m below minimum {min_vis:.0f} m"
                )

        # 5b. Capability translation check
        # If a capability profile is provided, verify every task is
        # translatable for this vehicle. A fixed-wing cannot hover;
        # a tower cannot navigate. These are hard rejections.
        if capability_profile is not None:
            for task in plan:
                try:
                    command_translator.translate(task, capability_profile)
                except TranslationError as e:
                    violations.append(
                        f"Task {task.get('order_index', '?')} "
                        f"({task.get('task_type')}) infeasible for "
                        f"{capability_profile.mobility}: {e}"
                    )

        # 5c. Effector validation (Phase 7)
        # If the plan fires effectors, the profile must declare them
        # and the mission must carry an authorization tier high enough
        # for each effector's declared minimum. Prohibitions also apply.
        if capability_profile is not None:
            self._check_effector_constraints(
                plan, capability_profile, constraints, violations,
            )

        # 6. Airspace constraints (airports, restricted zones)
        airspace = constraints.get("airspace")
        if airspace:
            self._check_airspace(plan, airspace, violations)

        # 7. Daylight constraint for vision-dependent missions
        solar = constraints.get("solar")
        mission_type = constraints.get("mission_type", "custom")
        require_daylight = constraints.get("require_daylight", None)

        # Default: inspect missions require daylight; others don't.
        if require_daylight is None:
            require_daylight = (mission_type == "inspect")

        if require_daylight and solar:
            if not solar.get("is_daylight", True):
                violations.append(
                    f"Mission requires daylight but sun elevation is "
                    f"{solar.get('sun_elevation_deg', 0):.1f}°"
                )
            elif solar.get("irradiance_wm2", 1000) < 150:
                warnings.append(
                    f"Low light ({solar.get('irradiance_wm2'):.0f} W/m²) — "
                    "inspection quality may be reduced"
                )

        return {
            "valid": len(violations) == 0,
            "violations": violations,
            "warnings": warnings,
            "estimated_energy_wh": round(energy_wh, 2),
            "battery_margin_pct": round(margin_pct, 2),
        }

    # ------------------------------------------------------------------
    # In-flight re-validation
    # ------------------------------------------------------------------
    def validate_in_flight(
        self,
        remaining_plan: List[Dict[str, Any]],
        constraints: Dict[str, Any],
        vehicle_telemetry: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Re-run validation against the remaining tasks using live telemetry.
        Called periodically by the MCE while a mission is executing.
        """
        max_alt = float(constraints.get("max_altitude", 120.0))
        geofence = constraints.get("geofence")
        min_battery_pct = float(constraints.get("min_battery_reserve_pct", 20.0))

        violations: List[str] = []
        battery_pct = float(vehicle_telemetry.get("battery", 0.0))

        # Recompute energy for tasks that are not yet completed
        current_pos = vehicle_telemetry.get("position", {"x": 0.0, "y": 0.0, "z": 0.0})
        pos_tuple = (current_pos["x"], current_pos["y"], current_pos["z"])
        energy_wh = self._estimate_energy(remaining_plan, pos_tuple)

        capacity_wh = float(constraints.get("battery_capacity_wh", 100.0))
        energy_pct = (energy_wh / capacity_wh) * 100.0
        margin_pct = battery_pct - energy_pct

        if margin_pct < 0:
            violations.append(
                f"Battery will not cover remaining plan: need {energy_pct:.1f}%, have {battery_pct:.1f}%"
            )
        elif margin_pct < min_battery_pct:
            violations.append(
                f"Battery margin below reserve: {margin_pct:.1f}% < {min_battery_pct}%"
            )

        if not vehicle_telemetry.get("gps_ok", True):
            violations.append("GPS lost in flight")

        if not vehicle_telemetry.get("motor_ok", True):
            violations.append("Motor failure detected in flight")

        # Geofence check on remaining navigate targets
        if geofence:
            for task in remaining_plan:
                params = task.get("parameters", {}) or {}
                x = params.get("x"); y = params.get("y")
                if x is not None and (x < geofence["min_x"] or x > geofence["max_x"]):
                    violations.append(f"Remaining task x={x} outside geofence")
                if y is not None and (y < geofence["min_y"] or y > geofence["max_y"]):
                    violations.append(f"Remaining task y={y} outside geofence")

        # Altitude check on remaining tasks
        for task in remaining_plan:
            z = (task.get("parameters") or {}).get("z")
            if z is not None and float(z) > max_alt:
                violations.append(f"Remaining task altitude {z} exceeds max {max_alt}")

        return {
            "valid": len(violations) == 0,
            "violations": violations,
            "estimated_remaining_energy_wh": round(energy_wh, 2),
            "battery_margin_pct": round(margin_pct, 2),
        }

    def _check_effector_constraints(
        self,
        plan: List[Dict[str, Any]],
        profile,
        constraints: Dict[str, Any],
        violations: List[str],
    ) -> None:
        """
        Validate every effector task in the plan against:
          - the vehicle's declared EffectorProfile(s)
          - the mission's authorization tier
          - the effector's immutable prohibitions

        Missing authorization_tier is treated as tier 0 (strictest):
        no effector above tier 0 can run without an explicit tier.
        """
        auth_tier = int(constraints.get("authorization_tier", 0))
        target_class = str(constraints.get("target_class", "unknown")).lower()
        in_civilian_airspace = bool(
            constraints.get("target_in_civilian_airspace", False)
        )

        for task in plan:
            ttype = str(task.get("task_type", "")).lower()
            params = task.get("parameters", {}) or {}

            # Resolve the effector id
            if ttype == "non_kinetic_intercept":
                effector_id = str(params.get("effect", "")).lower()
                if not effector_id:
                    violations.append(
                        f"Task {task.get('order_index', '?')} "
                        f"(non_kinetic_intercept) missing 'effect' parameter"
                    )
                    continue
            elif ttype in EFFECTOR_TASK_TYPES:
                effector_id = ttype
            else:
                continue

            # Look up on the profile
            effector = profile.get_effector(effector_id)
            if effector is None:
                available = [e.id for e in profile.effectors]
                violations.append(
                    f"Task {task.get('order_index', '?')} fires effector "
                    f"'{effector_id}' but vehicle '{profile.mobility}' does "
                    f"not carry it. Available: {available or ['none']}"
                )
                continue

            # Authorization tier check
            if effector.min_authorization_tier > auth_tier:
                violations.append(
                    f"Task {task.get('order_index', '?')} fires "
                    f"'{effector_id}' which requires authorization tier "
                    f">= {effector.min_authorization_tier}, mission tier is "
                    f"{auth_tier}"
                )

            # Prohibition checks
            for prohibition in effector.prohibitions:
                p = str(prohibition).lower()
                if p == "personnel" and target_class in ("person", "personnel", "human"):
                    violations.append(
                        f"Effector '{effector_id}' prohibits use against "
                        f"personnel, but target_class is '{target_class}'"
                    )
                elif p == "civilian_airspace" and in_civilian_airspace:
                    violations.append(
                        f"Effector '{effector_id}' prohibits use in civilian "
                        f"airspace, but the mission context is civilian airspace"
                    )

            # Kinetic effector requires an explicit authorizer
            if effector.category == "kinetic":
                if not params.get("authorized_by"):
                    violations.append(
                        f"Kinetic effector '{effector_id}' requires "
                        f"'authorized_by' (human authorizer identity). "
                        f"No autonomous kinetic action permitted."
                    )

    def _check_airspace(self, plan, airspace, violations):
        """Detect waypoint conflicts with airports and restricted zones."""
        import math as _m

        # Local NED -> lat/lng (uses ORIGIN lat/lng, NOT the geo service,
        # because this file lives in src/ and cannot import backend. We compute
        # directly from constraints["origin"] if provided.)
        origin = airspace.get("origin")
        if not origin:
            return
        lat0 = float(origin["lat"])
        lng0 = float(origin["lng"])
        m_per_deg_lat = 111320.0
        cos_lat = _m.cos(_m.radians(lat0))

        def local_to_ll(y_north, x_east):
            return (
                lat0 + y_north / m_per_deg_lat,
                lng0 + x_east / (m_per_deg_lat * cos_lat),
            )

        def haversine_km(lat1, lng1, lat2, lng2):
            R = 6371.0
            p1 = _m.radians(lat1); p2 = _m.radians(lat2)
            dp = _m.radians(lat2 - lat1); dl = _m.radians(lng2 - lng1)
            a = _m.sin(dp / 2) ** 2 + _m.cos(p1) * _m.cos(p2) * _m.sin(dl / 2) ** 2
            return 2 * R * _m.asin(_m.sqrt(a))

        def point_in_poly(lat, lng, poly):
            n = len(poly); inside = False; j = n - 1
            for i in range(n):
                yi = poly[i]["lat"]; xi = poly[i]["lng"]
                yj = poly[j]["lat"]; xj = poly[j]["lng"]
                if ((yi > lat) != (yj > lat)) and (lng < (xj - xi) * (lat - yi) / (yj - yi + 1e-12) + xi):
                    inside = not inside
                j = i
            return inside

        airports = airspace.get("airports", [])
        zones = airspace.get("restricted_zones", [])
        min_airport_km = float(airspace.get("min_airport_distance_km", 2.0))

        for task in plan:
            if task["task_type"] != "navigate":
                continue
            p = task.get("parameters", {}) or {}
            x = p.get("x"); y = p.get("y"); z = p.get("z", 0)
            if x is None or y is None:
                continue
            lat, lng = local_to_ll(y, x)

            # Airport proximity
            for ap in airports:
                d = haversine_km(lat, lng, ap["lat"], ap["lng"])
                if d < min_airport_km:
                    violations.append(
                        f"Task {task['order_index']} is {d:.2f} km from airport "
                        f"{ap.get('name', ap.get('id', '?'))} (min {min_airport_km} km)"
                    )

            # Restricted zones
            for zone in zones:
                max_alt = float(zone.get("max_altitude_m", 99999))
                if z > max_alt:
                    continue
                if point_in_poly(lat, lng, zone.get("polygon", [])):
                    violations.append(
                        f"Task {task['order_index']} is inside restricted zone "
                        f"'{zone.get('name', 'unnamed')}'"
                    )

    # ------------------------------------------------------------------
    # Energy model
    # ------------------------------------------------------------------
    def _estimate_energy(self, plan: List[Dict[str, Any]], start_pos) -> float:
        """
        Estimate energy in Wh for a task plan starting from `start_pos`.
        """
        x, y, z = float(start_pos[0]), float(start_pos[1]), float(start_pos[2])
        energy = 0.0

        for task in plan:
            ttype = task["task_type"]
            params = task.get("parameters", {}) or {}

            if ttype == "takeoff":
                target_z = float(params.get("altitude", 10.0))
                energy += abs(target_z - z) * self.WH_PER_METER_CLIMB
                z = target_z

            elif ttype == "navigate":
                tx = float(params.get("x", x))
                ty = float(params.get("y", y))
                tz = float(params.get("z", z))
                horiz = math.sqrt((tx - x) ** 2 + (ty - y) ** 2)
                vert = abs(tz - z)
                energy += horiz * self.WH_PER_METER_HORIZ
                energy += vert * self.WH_PER_METER_CLIMB
                x, y, z = tx, ty, tz

            elif ttype == "hover":
                secs = float(params.get("seconds", 5))
                energy += secs * self.HOVER_WH_PER_SEC

            elif ttype == "land":
                energy += z * self.WH_PER_METER_CLIMB
                z = 0.0

            # "inspect" and "wait" reserved for future expansion

        return energy
