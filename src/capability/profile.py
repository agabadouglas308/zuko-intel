"""
CapabilityProfile — declares what a vehicle can and cannot do.

Layer 2 of the agnostic architecture. Every mission task is validated
against the receiving vehicle's profile before the plan is certified.

The profile is stored as JSON on Vehicle.capabilities and is loaded
into memory by the CapabilityRegistry.
"""

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# Mobility types
# ---------------------------------------------------------------------------

class MobilityType(str, Enum):
    QUADCOPTER = "quadcopter"       # can hover, has altitude control
    FIXED_WING = "fixed_wing"       # cannot hover, must maintain forward speed
    ROVER = "rover"                 # ground vehicle, no altitude
    MARITIME = "maritime"           # boat/USV, no altitude
    TOWER = "tower"                 # fixed sensor, cannot move
    UNKNOWN = "unknown"


# ---------------------------------------------------------------------------
# Command primitives
# ---------------------------------------------------------------------------

class CommandPrimitive(str, Enum):
    # Movement / flight
    TAKEOFF = "takeoff"
    NAVIGATE = "navigate"
    HOVER = "hover"
    LOITER = "loiter"
    LAND = "land"
    STOP = "stop"
    RTL = "rtl"
    ABORT = "abort"

    # Non-kinetic, reversible
    OBSERVE = "observe"
    FOLLOW = "follow"                    # track / shadow a moving target
    WARN = "warn"                        # bundled acoustic + visual (back-compat)
    WARN_ACOUSTIC = "warn_acoustic"      # speaker / LRAD only
    WARN_VISUAL = "warn_visual"          # strobe / light only
    CONTAIN = "contain"                  # physical interposition

    # Non-kinetic effectors (fire a specific device)
    RF_JAM = "rf_jam"                    # sever C2 link
    GNSS_SPOOF = "gnss_spoof"            # feed false position
    PROTOCOL_TAKEOVER = "protocol_takeover"  # hijack control link
    LASER_DAZZLE = "laser_dazzle"        # blind optical sensors
    HPM = "hpm"                          # high-power microwave
    NET_CAPTURE = "net_capture"          # physical entanglement

    # Umbrella command — resolves to a specific effector via params
    NON_KINETIC_INTERCEPT = "non_kinetic_intercept"

    # Kinetic — defined but gated by policy; no path without human
    KINETIC_INTERCEPT = "kinetic_intercept"


# ---------------------------------------------------------------------------
# Default commands per mobility type
# ---------------------------------------------------------------------------

MOBILITY_DEFAULT_COMMANDS: Dict[MobilityType, List[CommandPrimitive]] = {
    MobilityType.QUADCOPTER: [
        CommandPrimitive.TAKEOFF, CommandPrimitive.NAVIGATE,
        CommandPrimitive.HOVER, CommandPrimitive.LOITER,
        CommandPrimitive.LAND,
        CommandPrimitive.RTL, CommandPrimitive.ABORT,
        CommandPrimitive.OBSERVE, CommandPrimitive.FOLLOW,
        CommandPrimitive.WARN,
        CommandPrimitive.WARN_ACOUSTIC, CommandPrimitive.WARN_VISUAL,
        CommandPrimitive.CONTAIN,
        CommandPrimitive.RF_JAM, CommandPrimitive.GNSS_SPOOF,
        CommandPrimitive.PROTOCOL_TAKEOVER,
        CommandPrimitive.LASER_DAZZLE, CommandPrimitive.HPM,
        CommandPrimitive.NET_CAPTURE,
        CommandPrimitive.NON_KINETIC_INTERCEPT,
        # KINETIC_INTERCEPT deliberately NOT in default — must be
        # explicitly granted by a profile with a KineticEffectorProfile.
    ],
    MobilityType.FIXED_WING: [
        CommandPrimitive.TAKEOFF, CommandPrimitive.NAVIGATE,
        CommandPrimitive.LOITER,
        CommandPrimitive.LAND,
        CommandPrimitive.RTL, CommandPrimitive.ABORT,
        CommandPrimitive.OBSERVE, CommandPrimitive.FOLLOW,
        CommandPrimitive.WARN,
        CommandPrimitive.WARN_ACOUSTIC, CommandPrimitive.WARN_VISUAL,
        CommandPrimitive.RF_JAM, CommandPrimitive.GNSS_SPOOF,
        CommandPrimitive.LASER_DAZZLE, CommandPrimitive.HPM,
    ],
    MobilityType.ROVER: [
        CommandPrimitive.NAVIGATE, CommandPrimitive.STOP,
        CommandPrimitive.RTL,
        CommandPrimitive.ABORT,
        CommandPrimitive.OBSERVE, CommandPrimitive.FOLLOW,
        CommandPrimitive.WARN,
        CommandPrimitive.WARN_ACOUSTIC, CommandPrimitive.WARN_VISUAL,
        CommandPrimitive.CONTAIN,
        CommandPrimitive.NET_CAPTURE,
        CommandPrimitive.NON_KINETIC_INTERCEPT,
    ],
    MobilityType.MARITIME: [
        CommandPrimitive.NAVIGATE, CommandPrimitive.STOP,
        CommandPrimitive.RTL,
        CommandPrimitive.ABORT,
        CommandPrimitive.OBSERVE, CommandPrimitive.FOLLOW,
        CommandPrimitive.WARN,
        CommandPrimitive.WARN_ACOUSTIC, CommandPrimitive.WARN_VISUAL,
    ],
    MobilityType.TOWER: [
        CommandPrimitive.OBSERVE,
        CommandPrimitive.WARN,
        CommandPrimitive.WARN_ACOUSTIC, CommandPrimitive.WARN_VISUAL,
        CommandPrimitive.RF_JAM, CommandPrimitive.GNSS_SPOOF,
        CommandPrimitive.LASER_DAZZLE, CommandPrimitive.HPM,
    ],
    MobilityType.UNKNOWN: [
        CommandPrimitive.OBSERVE,
    ],
}


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------

@dataclass
class EffectorProfile:
    """
    Declares a physical non-kinetic or kinetic effector a vehicle carries.

    The PCS uses this to validate that:
      - the vehicle actually has the effector being fired
      - the engagement's authorization tier meets min_authorization_tier
      - no immutable prohibition is violated
    """
    id: str                          # e.g. "rf_jammer", "net_capture", "laser_dazzler"
    category: str                    # "electronic" | "directed_energy" | "cyber" | "physical" | "kinetic"
    lethality: str                   # "reversible" | "non_lethal" | "lethal_to_equipment" | "lethal"
    min_authorization_tier: int      # 0-7, matches reaction policy ladder
    range_m: float = 0.0
    prohibitions: List[str] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(
            id=str(data.get("id", "")),
            category=str(data.get("category", "unknown")),
            lethality=str(data.get("lethality", "unknown")),
            min_authorization_tier=int(data.get("min_authorization_tier", 5)),
            range_m=float(data.get("range_m", 0.0)),
            prohibitions=list(data.get("prohibitions", [])),
        )


@dataclass
class CapabilityProfile:
    mobility: str = MobilityType.UNKNOWN.value
    has_altitude_control: bool = False
    has_heading_control: bool = True
    can_hover: bool = False

    max_horizontal_mps: float = 10.0
    max_climb_mps: float = 3.0
    max_turn_rate_dps: float = 90.0

    battery_capacity_wh: float = 100.0
    max_flight_time_s: float = 1200.0

    sensors: List[str] = field(default_factory=list)
    actuators: List[str] = field(default_factory=list)

    health_signals: List[str] = field(default_factory=lambda: ["gps", "imu", "motor"])

    commands: List[str] = field(default_factory=list)
    effectors: List["EffectorProfile"] = field(default_factory=list)

    # ------------------------------------------------------------------
    # Factory helpers
    # ------------------------------------------------------------------
    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "CapabilityProfile":
        # If no data at all, default to a permissive quadcopter. This
        # matches the registry's fallback behavior and prevents legacy
        # vehicles (which predate Layer 2) from being hard-rejected by
        # the capability gate.
        if not data:
            profile = cls()
            profile.mobility = MobilityType.QUADCOPTER.value
            profile.has_altitude_control = True
            profile.can_hover = True
            profile.commands = [c.value for c in MOBILITY_DEFAULT_COMMANDS[MobilityType.QUADCOPTER]]
            return profile

        profile = cls()
        # If mobility is missing, default to quadcopter (permissive).
        profile.mobility = data.get("mobility", MobilityType.QUADCOPTER.value)
        profile.has_altitude_control = bool(data.get("has_altitude_control", profile.has_altitude_control))
        profile.has_heading_control = bool(data.get("has_heading_control", profile.has_heading_control))
        profile.can_hover = bool(data.get("can_hover", profile.can_hover))
        profile.max_horizontal_mps = float(data.get("max_horizontal_mps", profile.max_horizontal_mps))
        profile.max_climb_mps = float(data.get("max_climb_mps", profile.max_climb_mps))
        profile.max_turn_rate_dps = float(data.get("max_turn_rate_dps", profile.max_turn_rate_dps))
        profile.battery_capacity_wh = float(data.get("battery_capacity_wh", profile.battery_capacity_wh))
        profile.max_flight_time_s = float(data.get("max_flight_time_s", profile.max_flight_time_s))
        profile.sensors = list(data.get("sensors", profile.sensors))
        profile.actuators = list(data.get("actuators", profile.actuators))
        profile.health_signals = list(data.get("health_signals", profile.health_signals))

        # Commands: use provided list, else fall back to mobility default
        provided_commands = data.get("commands")
        if provided_commands:
            profile.commands = list(provided_commands)
        else:
            try:
                mt = MobilityType(profile.mobility)
            except ValueError:
                mt = MobilityType.UNKNOWN
            profile.commands = [c.value for c in MOBILITY_DEFAULT_COMMANDS.get(mt, [])]

        # Effectors: parse the declarative list (may be empty)
        raw_effectors = data.get("effectors") or []
        profile.effectors = []
        for e in raw_effectors:
            if isinstance(e, EffectorProfile):
                profile.effectors.append(e)
            elif isinstance(e, dict):
                profile.effectors.append(EffectorProfile.from_dict(e))

        return profile

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["effectors"] = [e.to_dict() for e in self.effectors]
        return d

    # ------------------------------------------------------------------
    # Query helpers
    # ------------------------------------------------------------------
    def supports(self, command: str) -> bool:
        return command in self.commands

    def has_effector(self, effector_id: str) -> bool:
        """True if this vehicle declares a specific effector."""
        return any(e.id == effector_id for e in self.effectors)

    def get_effector(self, effector_id: str) -> Optional["EffectorProfile"]:
        for e in self.effectors:
            if e.id == effector_id:
                return e
        return None

    def effectors_by_category(self, category: str) -> List["EffectorProfile"]:
        return [e for e in self.effectors if e.category == category]

    def mobility_type(self) -> MobilityType:
        try:
            return MobilityType(self.mobility)
        except ValueError:
            return MobilityType.UNKNOWN

    def summary(self) -> str:
        return (
            f"{self.mobility} "
            f"(hover={self.can_hover}, alt={self.has_altitude_control}, "
            f"speed={self.max_horizontal_mps} m/s, "
            f"endurance={self.max_flight_time_s}s, "
            f"commands={len(self.commands)})"
        )
