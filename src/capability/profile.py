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
    TAKEOFF = "takeoff"
    NAVIGATE = "navigate"
    HOVER = "hover"
    LOITER = "loiter"
    LAND = "land"
    STOP = "stop"
    RTL = "rtl"
    ABORT = "abort"
    WARN = "warn"
    CONTAIN = "contain"
    OBSERVE = "observe"


# ---------------------------------------------------------------------------
# Default commands per mobility type
# ---------------------------------------------------------------------------

MOBILITY_DEFAULT_COMMANDS: Dict[MobilityType, List[CommandPrimitive]] = {
    MobilityType.QUADCOPTER: [
        CommandPrimitive.TAKEOFF, CommandPrimitive.NAVIGATE,
        CommandPrimitive.HOVER, CommandPrimitive.LAND,
        CommandPrimitive.RTL, CommandPrimitive.ABORT,
        CommandPrimitive.WARN, CommandPrimitive.CONTAIN,
        CommandPrimitive.OBSERVE,
    ],
    MobilityType.FIXED_WING: [
        CommandPrimitive.TAKEOFF, CommandPrimitive.NAVIGATE,
        CommandPrimitive.LOITER,
        CommandPrimitive.LAND,
        CommandPrimitive.RTL, CommandPrimitive.ABORT,
        CommandPrimitive.OBSERVE,
    ],
    MobilityType.ROVER: [
        CommandPrimitive.NAVIGATE, CommandPrimitive.STOP,
        CommandPrimitive.RTL,
        CommandPrimitive.ABORT, CommandPrimitive.WARN,
        CommandPrimitive.CONTAIN, CommandPrimitive.OBSERVE,
    ],
    MobilityType.MARITIME: [
        CommandPrimitive.NAVIGATE, CommandPrimitive.STOP,
        CommandPrimitive.RTL,
        CommandPrimitive.ABORT, CommandPrimitive.WARN,
        CommandPrimitive.OBSERVE,
    ],
    MobilityType.TOWER: [
        CommandPrimitive.OBSERVE, CommandPrimitive.WARN,
    ],
    MobilityType.UNKNOWN: [
        CommandPrimitive.OBSERVE,
    ],
}


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------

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

        return profile

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    # ------------------------------------------------------------------
    # Query helpers
    # ------------------------------------------------------------------
    def supports(self, command: str) -> bool:
        return command in self.commands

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
