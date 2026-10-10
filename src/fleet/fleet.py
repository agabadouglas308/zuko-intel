"""
Fleet — hierarchical group of vehicles with explicit roles.

A fleet is an organizational unit. It declares:
  - who belongs to it
  - what role each member plays
  - who leads it (leader role)
  - whether it has a parent (for hierarchy)

Design (borrowed from Shield AI's swarm pattern):
  - Leader: coordinates, makes decisions when comms to ground drop
  - Follower: executes assigned tasks under leader coordination
  - Sensor: observation only, no effectors
  - Relay: comms bridge, positioned for line-of-sight
  - Effector: weapons/non-kinetic platform (gated by effector profile)

Fleets are pure data. No I/O. No MCE knowledge. Testable in isolation.
"""
import uuid
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional


class FleetRole(str, Enum):
    LEADER = "leader"
    FOLLOWER = "follower"
    SENSOR = "sensor"
    RELAY = "relay"
    EFFECTOR = "effector"


@dataclass
class FleetMember:
    vehicle_id: str
    role: str = FleetRole.FOLLOWER.value
    # Optional per-member metadata: preferred station, effector loadout, etc.
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FleetMember":
        return cls(
            vehicle_id=str(data["vehicle_id"]),
            role=str(data.get("role") or FleetRole.FOLLOWER.value),
            metadata=dict(data.get("metadata") or {}),
        )


@dataclass
class Fleet:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = "Unnamed Fleet"
    members: List[FleetMember] = field(default_factory=list)
    parent_fleet_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    # Optional comms-loss policy for this fleet. If None, no action.
    comms_loss_policy: Optional["CommsLossPolicy"] = None

    # ------------------------------------------------------------------
    # Member queries
    # ------------------------------------------------------------------
    def get_member(self, vehicle_id: str) -> Optional[FleetMember]:
        for m in self.members:
            if m.vehicle_id == vehicle_id:
                return m
        return None

    def get_members_by_role(self, role: str) -> List[FleetMember]:
        return [m for m in self.members if m.role == role]

    def get_leader(self) -> Optional[FleetMember]:
        leaders = self.get_members_by_role(FleetRole.LEADER.value)
        return leaders[0] if leaders else None

    def get_followers(self) -> List[FleetMember]:
        return self.get_members_by_role(FleetRole.FOLLOWER.value)

    def get_effectors(self) -> List[FleetMember]:
        return self.get_members_by_role(FleetRole.EFFECTOR.value)

    def get_vehicle_ids(self) -> List[str]:
        return [m.vehicle_id for m in self.members]

    # ------------------------------------------------------------------
    # Mutation
    # ------------------------------------------------------------------
    def add_member(self, vehicle_id: str, role: str = FleetRole.FOLLOWER.value,
                   metadata: Optional[Dict[str, Any]] = None) -> FleetMember:
        # Only one leader allowed
        if role == FleetRole.LEADER.value:
            existing = self.get_leader()
            if existing and existing.vehicle_id != vehicle_id:
                raise ValueError(
                    f"Fleet '{self.name}' already has leader "
                    f"'{existing.vehicle_id}'. Demote it first."
                )
        # No duplicates
        if self.get_member(vehicle_id):
            raise ValueError(f"Vehicle '{vehicle_id}' already in fleet")
        member = FleetMember(
            vehicle_id=vehicle_id,
            role=role,
            metadata=metadata or {},
        )
        self.members.append(member)
        return member

    def remove_member(self, vehicle_id: str) -> bool:
        before = len(self.members)
        self.members = [m for m in self.members if m.vehicle_id != vehicle_id]
        return len(self.members) < before

    def set_role(self, vehicle_id: str, role: str) -> bool:
        m = self.get_member(vehicle_id)
        if not m:
            return False
        if role == FleetRole.LEADER.value:
            # Demote any existing leader first
            for other in self.members:
                if other.role == FleetRole.LEADER.value and other.vehicle_id != vehicle_id:
                    other.role = FleetRole.FOLLOWER.value
        m.role = role
        return True

    # ------------------------------------------------------------------
    # Serialization
    # ------------------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "members": [m.to_dict() for m in self.members],
            "parent_fleet_id": self.parent_fleet_id,
            "metadata": self.metadata,
            "comms_loss_policy": (
                self.comms_loss_policy.to_dict()
                if self.comms_loss_policy else None
            ),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Fleet":
        clp_raw = data.get("comms_loss_policy")
        clp = None
        if clp_raw:
            from src.fleet.comms_loss import CommsLossPolicy
            clp = CommsLossPolicy.from_dict(clp_raw)
        f = cls(
            id=str(data.get("id") or uuid.uuid4()),
            name=str(data.get("name") or "Unnamed Fleet"),
            parent_fleet_id=data.get("parent_fleet_id") or None,
            metadata=dict(data.get("metadata") or {}),
            comms_loss_policy=clp,
        )
        for m in (data.get("members") or []):
            f.members.append(FleetMember.from_dict(m))
        return f
