"""
CommandTranslator — turns a mission task plus a capability profile into
the vehicle-specific command sequence that the backend can execute.

This is the operational heart of Layer 2. Without it, the mission engine
would have to know which vehicle it is driving. With it, the engine emits
abstract tasks and the translator handles the vehicle class.

Translation rules:

    takeoff     -> supported by quadcopter, fixed_wing
    navigate    -> 1:1 for quadcopter and rover (rover strips z)
                -> 1:N for fixed_wing (fly through + loiter to stay on station)
                -> rejected for tower
    hover       -> 1:1 for quadcopter
                -> converted to loiter for fixed_wing
                -> rejected for rover, maritime, tower
    land        -> land for quadcopter, fixed_wing
                -> stop for rover, maritime
                -> rejected for tower
    rtl         -> all mobile vehicles
    abort       -> all mobile vehicles
    warn        -> any vehicle with the warn command
    contain     -> quadcopter, rover
    observe     -> any vehicle with the observe command

An infeasible task raises TranslationError, which the planner catches
and reports as a plan-level violation.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List

from src.capability.profile import CapabilityProfile, MobilityType, CommandPrimitive


class TranslationError(Exception):
    """Raised when a task cannot be translated for a given vehicle."""
    pass


@dataclass
class TranslatedCommand:
    action: str
    parameters: Dict[str, Any] = field(default_factory=dict)
    note: str = ""
    wait_after: float = 0.0


class CommandTranslator:
    def translate(
        self,
        task: Dict[str, Any],
        profile: CapabilityProfile,
    ) -> List[TranslatedCommand]:
        ttype = (task.get("task_type") or "").lower()
        params = task.get("parameters", {}) or {}

        if ttype == CommandPrimitive.TAKEOFF.value:
            return self._translate_takeoff(params, profile)
        if ttype == CommandPrimitive.NAVIGATE.value:
            return self._translate_navigate(params, profile)
        if ttype == CommandPrimitive.HOVER.value:
            return self._translate_hover(params, profile)
        if ttype == CommandPrimitive.LAND.value:
            return self._translate_land(params, profile)
        if ttype == CommandPrimitive.RTL.value:
            return self._translate_rtl(params, profile)
        if ttype == CommandPrimitive.ABORT.value:
            return self._translate_abort(params, profile)
        if ttype == CommandPrimitive.WARN.value:
            return self._translate_warn(params, profile)
        if ttype == CommandPrimitive.CONTAIN.value:
            return self._translate_contain(params, profile)
        if ttype == CommandPrimitive.OBSERVE.value:
            return self._translate_observe(params, profile)

        raise TranslationError(f"Unknown task type: {ttype}")

    # ------------------------------------------------------------------
    # Individual task translators
    # ------------------------------------------------------------------
    def _translate_takeoff(self, params: Dict[str, Any], profile: CapabilityProfile) -> List[TranslatedCommand]:
        alt = float(params.get("altitude", 10.0))
        if profile.mobility_type() == MobilityType.QUADCOPTER:
            return [TranslatedCommand("takeoff", {"altitude": alt}, "vertical takeoff")]
        if profile.mobility_type() == MobilityType.FIXED_WING:
            return [TranslatedCommand("takeoff", {"altitude": alt}, "catapult or runway takeoff")]
        raise TranslationError(
            f"Vehicle type '{profile.mobility}' cannot take off"
        )

    def _translate_navigate(self, params: Dict[str, Any], profile: CapabilityProfile) -> List[TranslatedCommand]:
        x = float(params.get("x", 0.0))
        y = float(params.get("y", 0.0))
        z = float(params.get("z", 10.0))
        mt = profile.mobility_type()

        if mt == MobilityType.TOWER:
            raise TranslationError("Tower cannot navigate")

        if mt == MobilityType.ROVER or mt == MobilityType.MARITIME:
            return [TranslatedCommand("navigate", {"x": x, "y": y}, "ground/sea navigate, no altitude")]

        if mt == MobilityType.FIXED_WING:
            # Fly through the waypoint at cruise altitude, then loiter on station
            return [
                TranslatedCommand("navigate", {"x": x, "y": y, "z": z}, "fly-through waypoint"),
                TranslatedCommand(
                    "loiter",
                    {"x": x, "y": y, "radius_m": 50.0, "seconds": 30},
                    "fixed-wing loiter on station (no hover)",
                ),
            ]

        # Default: quadcopter
        return [TranslatedCommand("navigate", {"x": x, "y": y, "z": z}, "direct navigate")]

    def _translate_hover(self, params: Dict[str, Any], profile: CapabilityProfile) -> List[TranslatedCommand]:
        secs = int(params.get("seconds", 5))
        mt = profile.mobility_type()

        if mt == MobilityType.QUADCOPTER and profile.can_hover:
            return [TranslatedCommand("hover", {"seconds": secs}, "hover in place")]

        if mt == MobilityType.FIXED_WING:
            return [TranslatedCommand(
                "loiter",
                {"seconds": secs, "radius_m": 50.0},
                "fixed-wing cannot hover; loiter at current position",
            )]

        raise TranslationError(
            f"Vehicle type '{profile.mobility}' cannot hover or loiter"
        )

    def _translate_land(self, params: Dict[str, Any], profile: CapabilityProfile) -> List[TranslatedCommand]:
        mt = profile.mobility_type()
        if mt == MobilityType.QUADCOPTER or mt == MobilityType.FIXED_WING:
            return [TranslatedCommand("land", {}, "vertical or runway landing")]
        if mt == MobilityType.ROVER or mt == MobilityType.MARITIME:
            return [TranslatedCommand("stop", {}, "stop at current position (no landing)")]
        raise TranslationError(f"Vehicle type '{profile.mobility}' cannot land")

    def _translate_rtl(self, params: Dict[str, Any], profile: CapabilityProfile) -> List[TranslatedCommand]:
        if profile.mobility_type() == MobilityType.TOWER:
            raise TranslationError("Tower cannot return to launch")
        return [TranslatedCommand("rtl", {}, "return to launch")]

    def _translate_abort(self, params: Dict[str, Any], profile: CapabilityProfile) -> List[TranslatedCommand]:
        if profile.mobility_type() == MobilityType.TOWER:
            raise TranslationError("Tower cannot abort")
        return [TranslatedCommand("abort", {}, "abort mission")]

    def _translate_warn(self, params: Dict[str, Any], profile: CapabilityProfile) -> List[TranslatedCommand]:
        if "warn" not in profile.actuators and not profile.supports("warn"):
            raise TranslationError(
                f"Vehicle '{profile.mobility}' has no warn actuator"
            )
        return [TranslatedCommand(
            "warn",
            {"intensity": params.get("intensity", "high")},
            "activate warning lights and speaker",
        )]

    def _translate_contain(self, params: Dict[str, Any], profile: CapabilityProfile) -> List[TranslatedCommand]:
        mt = profile.mobility_type()
        if mt not in (MobilityType.QUADCOPTER, MobilityType.ROVER):
            raise TranslationError(
                f"Vehicle type '{profile.mobility}' cannot contain"
            )
        return [TranslatedCommand(
            "contain",
            {
                "standoff_m": params.get("standoff_m", 15.0),
                "duration_s": params.get("duration_s", 60),
            },
            "interpose between threat and protected asset",
        )]

    def _translate_observe(self, params: Dict[str, Any], profile: CapabilityProfile) -> List[TranslatedCommand]:
        if "camera" not in profile.sensors and "observe" not in profile.commands:
            raise TranslationError(
                f"Vehicle '{profile.mobility}' has no observation capability"
            )
        return [TranslatedCommand(
            "observe",
            {"duration_s": params.get("duration_s", 30)},
            "passive observation",
        )]

    # ------------------------------------------------------------------
    # Plan-level translation
    # ------------------------------------------------------------------
    def translate_plan(
        self,
        plan: List[Dict[str, Any]],
        profile: CapabilityProfile,
    ) -> List[TranslatedCommand]:
        """
        Translate a full task graph for a single vehicle.
        Raises TranslationError on the first infeasible task.
        """
        commands: List[TranslatedCommand] = []
        for idx, task in enumerate(plan):
            try:
                commands.extend(self.translate(task, profile))
            except TranslationError as e:
                raise TranslationError(
                    f"Task {idx} ({task.get('task_type')}) infeasible for "
                    f"{profile.mobility}: {e}"
                ) from e
        return commands


command_translator = CommandTranslator()
