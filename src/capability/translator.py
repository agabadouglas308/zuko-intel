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
        if ttype == CommandPrimitive.FOLLOW.value:
            return self._translate_follow(params, profile)
        if ttype == CommandPrimitive.WARN_ACOUSTIC.value:
            return self._translate_warn_acoustic(params, profile)
        if ttype == CommandPrimitive.WARN_VISUAL.value:
            return self._translate_warn_visual(params, profile)
        if ttype == CommandPrimitive.NON_KINETIC_INTERCEPT.value:
            return self._translate_non_kinetic_intercept(params, profile)
        if ttype == CommandPrimitive.KINETIC_INTERCEPT.value:
            return self._translate_kinetic_intercept(params, profile)
        if ttype in (
            CommandPrimitive.RF_JAM.value,
            CommandPrimitive.GNSS_SPOOF.value,
            CommandPrimitive.PROTOCOL_TAKEOVER.value,
            CommandPrimitive.LASER_DAZZLE.value,
            CommandPrimitive.HPM.value,
            CommandPrimitive.NET_CAPTURE.value,
        ):
            return self._translate_effector(ttype, params, profile)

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
    # Phase 7 — new effectors
    # ------------------------------------------------------------------
    def _translate_follow(self, params: Dict[str, Any], profile: CapabilityProfile) -> List[TranslatedCommand]:
        """
        Follow = navigate to a moving target's current position, then
        loiter on station. A fixed-wing loiters; a quadcopter hovers.
        """
        x = float(params.get("x", 0.0))
        y = float(params.get("y", 0.0))
        z = float(params.get("z", 10.0))
        mt = profile.mobility_type()

        if mt == MobilityType.TOWER:
            raise TranslationError("Tower cannot follow a target")

        if mt == MobilityType.ROVER or mt == MobilityType.MARITIME:
            return [TranslatedCommand(
                "navigate", {"x": x, "y": y},
                "ground/sea follow, no altitude",
            )]

        if mt == MobilityType.FIXED_WING:
            return [
                TranslatedCommand("navigate", {"x": x, "y": y, "z": z}, "fly-through target"),
                TranslatedCommand(
                    "loiter",
                    {"x": x, "y": y, "radius_m": 50.0, "seconds": 30},
                    "fixed-wing loiter on target",
                ),
            ]

        # quadcopter
        return [TranslatedCommand("navigate", {"x": x, "y": y, "z": z}, "follow target")]

    def _translate_warn_acoustic(self, params: Dict[str, Any], profile: CapabilityProfile) -> List[TranslatedCommand]:
        if "speaker" not in profile.actuators and not profile.supports("warn_acoustic"):
            raise TranslationError(
                f"Vehicle '{profile.mobility}' has no acoustic warning capability"
            )
        return [TranslatedCommand(
            "warn_acoustic",
            {"intensity": params.get("intensity", "high")},
            "acoustic warning only (speaker/LRAD)",
        )]

    def _translate_warn_visual(self, params: Dict[str, Any], profile: CapabilityProfile) -> List[TranslatedCommand]:
        if "light" not in profile.actuators and not profile.supports("warn_visual"):
            raise TranslationError(
                f"Vehicle '{profile.mobility}' has no visual warning capability"
            )
        return [TranslatedCommand(
            "warn_visual",
            {"pattern": params.get("pattern", "strobe")},
            "visual warning only (strobe/beacon)",
        )]

    def _translate_non_kinetic_intercept(
        self, params: Dict[str, Any], profile: CapabilityProfile
    ) -> List[TranslatedCommand]:
        """
        Umbrella command. The `effect` parameter picks the actual
        effector. The profile must declare it via an EffectorProfile.
        """
        effect = str(params.get("effect", "")).lower()
        if not effect:
            raise TranslationError("non_kinetic_intercept requires an 'effect' parameter")

        # The effect name maps 1:1 to an effector ID on the profile.
        if not profile.has_effector(effect):
            available = [e.id for e in profile.effectors]
            raise TranslationError(
                f"Vehicle '{profile.mobility}' does not carry effector '{effect}'. "
                f"Available: {available or ['none']}"
            )

        effector = profile.get_effector(effect)
        return [TranslatedCommand(
            effect,  # the emitted command IS the effector id
            {
                "standoff_m": float(params.get("standoff_m", 20.0)),
                "duration_s": int(params.get("duration_s", 15)),
                "target": params.get("target"),
            },
            f"non-kinetic intercept via {effector.category} ({effector.lethality})",
        )]

    def _translate_effector(
        self, ttype: str, params: Dict[str, Any], profile: CapabilityProfile
    ) -> List[TranslatedCommand]:
        """
        Direct effector commands (rf_jam, gnss_spoof, etc.). Same
        validation path as the umbrella: the profile must declare the
        effector by ID.
        """
        if not profile.has_effector(ttype):
            available = [e.id for e in profile.effectors]
            raise TranslationError(
                f"Vehicle '{profile.mobility}' does not carry effector '{ttype}'. "
                f"Available: {available or ['none']}"
            )
        effector = profile.get_effector(ttype)
        return [TranslatedCommand(
            ttype,
            {
                "standoff_m": float(params.get("standoff_m", 20.0)),
                "duration_s": int(params.get("duration_s", 15)),
                "target": params.get("target"),
            },
            f"{effector.category} effector ({effector.lethality})",
        )]

    def _translate_kinetic_intercept(
        self, params: Dict[str, Any], profile: CapabilityProfile
    ) -> List[TranslatedCommand]:
        """
        Kinetic effector. Architecturally gated: the profile must
        declare a KineticEffectorProfile, AND the caller must supply
        an `authorized_by` field (an operator identity). Without both,
        translation raises.

        The decision chain will record which operator authorized this.
        There is no path from policy to kinetic without a human.
        """
        if not profile.has_effector("kinetic_intercept"):
            raise TranslationError(
                "Vehicle does not carry a kinetic effector. "
                "Kinetic effectors must be explicitly declared in the profile."
            )
        authorized_by = params.get("authorized_by")
        if not authorized_by:
            raise TranslationError(
                "kinetic_intercept requires 'authorized_by' — the identity of "
                "the human authorizer. No autonomous kinetic action is permitted."
            )
        return [TranslatedCommand(
            "kinetic_intercept",
            {
                "target": params.get("target"),
                "authorized_by": authorized_by,
                "authorization_ts": params.get("authorization_ts"),
            },
            f"kinetic intercept AUTHORIZED BY {authorized_by}",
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
