"""
SwarmPolicyEngine — collective behavior rules for a fleet.

Policies implemented:

  1. Leader handoff
     If the leader loses comms for > comms_timeout_s, or is failed,
     promote the best follower (highest battery, healthy) to leader.

  2. Relay reassignment
     If a member loses comms but has a healthy follower within
     relay_range_m, dispatch that follower to the midpoint between
     the ground origin and the lost member.

  3. Effector freeze
     If any member fired an effector within effector_freeze_window_s,
     all other members within effector_freeze_radius_m are told to
     hold position until the freeze window expires.

Each rule returns zero or more PolicyActions. The caller (MCE)
decides what to do — typically translating them into commands and
appending a decision-chain node.

This module is pure. Deterministic. No I/O. Testable in isolation.
"""
import math
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

from src.fleet.fleet import Fleet, FleetRole


# ---------------------------------------------------------------------------
# Action type
# ---------------------------------------------------------------------------

@dataclass
class PolicyAction:
    kind: str                       # promote_leader | relay_position | hold_position
    vehicle_id: str
    reason: str
    parameters: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class SwarmPolicyEngine:
    def __init__(
        self,
        comms_timeout_s: float = 5.0,
        relay_range_m: float = 200.0,
        effector_freeze_radius_m: float = 100.0,
        effector_freeze_window_s: float = 30.0,
        promote_min_battery_pct: float = 20.0,
    ):
        self.comms_timeout_s = comms_timeout_s
        self.relay_range_m = relay_range_m
        self.effector_freeze_radius_m = effector_freeze_radius_m
        self.effector_freeze_window_s = effector_freeze_window_s
        self.promote_min_battery_pct = promote_min_battery_pct

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def evaluate(
        self,
        fleet: Fleet,
        telemetry: Dict[str, Dict[str, Any]],
        comms_last_seen: Dict[str, float],
        now: float,
        active_effector_events: Optional[List[Dict[str, Any]]] = None,
        ground_origin: Optional[Dict[str, float]] = None,
    ) -> List[PolicyAction]:
        actions: List[PolicyAction] = []
        actions.extend(
            self._comms_loss(fleet, comms_last_seen, now)
        )
        actions.extend(
            self._leader_handoff(fleet, telemetry, comms_last_seen, now)
        )
        actions.extend(
            self._relay_reassignment(
                fleet, telemetry, comms_last_seen, now, ground_origin,
            )
        )
        actions.extend(
            self._effector_freeze(
                fleet, telemetry, active_effector_events or [], now,
            )
        )
        return actions

    # ------------------------------------------------------------------
    # Rule 1 — leader handoff
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # Rule 0 — comms loss policy
    # ------------------------------------------------------------------
    def _comms_loss(
        self,
        fleet: Fleet,
        comms_last_seen: Dict[str, float],
        now: float,
    ) -> List[PolicyAction]:
        """
        If the fleet declares a comms-loss policy and any member's
        last-seen exceeds the policy timeout, emit an action for it.
        Default action `continue` is a no-op.
        """
        actions: List[PolicyAction] = []
        policy = getattr(fleet, "comms_loss_policy", None)
        if policy is None or policy.is_noop():
            return actions

        for m in fleet.members:
            last = float(comms_last_seen.get(m.vehicle_id, 0.0))
            if last == 0.0:
                continue
            if now - last <= policy.timeout_s:
                continue
            actions.append(PolicyAction(
                kind=f"comms_loss_{policy.action}",
                vehicle_id=m.vehicle_id,
                reason=(
                    f"No ground link for {now - last:.0f}s "
                    f"(threshold {policy.timeout_s:.0f}s) — "
                    f"action: {policy.action}"
                ),
                parameters={
                    "action": policy.action,
                    "silent_s": round(now - last, 1),
                    "timeout_s": policy.timeout_s,
                },
            ))
        return actions

    def _leader_handoff(
        self,
        fleet: Fleet,
        telemetry: Dict[str, Dict[str, Any]],
        comms_last_seen: Dict[str, float],
        now: float,
    ) -> List[PolicyAction]:
        actions: List[PolicyAction] = []
        leader = fleet.get_leader()

        # Healthy leader — no action
        if leader is not None and self._is_healthy(
            leader.vehicle_id, telemetry, comms_last_seen, now,
        ):
            return actions

        # Find best candidate
        candidates: List[tuple] = []
        for m in fleet.members:
            if leader and m.vehicle_id == leader.vehicle_id:
                continue
            if not self._is_healthy(m.vehicle_id, telemetry, comms_last_seen, now):
                continue
            battery = self._battery(m.vehicle_id, telemetry)
            if battery < self.promote_min_battery_pct:
                continue
            candidates.append((m, battery))

        if not candidates:
            return actions

        candidates.sort(key=lambda x: -x[1])
        winner, battery = candidates[0]

        reason = (
            "no leader assigned" if leader is None
            else f"leader '{leader.vehicle_id}' lost comms or failed"
        )
        actions.append(PolicyAction(
            kind="promote_leader",
            vehicle_id=winner.vehicle_id,
            reason=reason,
            parameters={"battery": round(battery, 1)},
        ))
        return actions

    # ------------------------------------------------------------------
    # Rule 2 — relay reassignment
    # ------------------------------------------------------------------
    def _relay_reassignment(
        self,
        fleet: Fleet,
        telemetry: Dict[str, Dict[str, Any]],
        comms_last_seen: Dict[str, float],
        now: float,
        ground_origin: Optional[Dict[str, float]],
    ) -> List[PolicyAction]:
        actions: List[PolicyAction] = []
        if not ground_origin:
            return actions

        for m in fleet.members:
            # Only act on members that are actually lost
            if self._is_healthy(m.vehicle_id, telemetry, comms_last_seen, now):
                continue
            # Skip if it's already a relay (the current relay handles it)
            if m.role == FleetRole.RELAY.value:
                continue

            lost_pos = (telemetry.get(m.vehicle_id) or {}).get("position") or {}
            if not lost_pos:
                continue

            # Find nearest healthy follower within relay range
            best: Optional[tuple] = None
            for other in fleet.members:
                if other.vehicle_id == m.vehicle_id:
                    continue
                if other.role != FleetRole.FOLLOWER.value:
                    continue
                if not self._is_healthy(
                    other.vehicle_id, telemetry, comms_last_seen, now,
                ):
                    continue

                other_pos = (telemetry.get(other.vehicle_id) or {}).get("position") or {}
                if not other_pos:
                    continue

                d = self._dist(other_pos, lost_pos)
                if d <= self.relay_range_m:
                    if best is None or d < best[1]:
                        best = (other, d)

            if best is None:
                continue

            relay, dist = best
            mid_x = (ground_origin.get("x", 0.0) + lost_pos.get("x", 0.0)) / 2.0
            mid_y = (ground_origin.get("y", 0.0) + lost_pos.get("y", 0.0)) / 2.0
            mid_z = max(lost_pos.get("z", 20.0), 20.0)

            actions.append(PolicyAction(
                kind="relay_position",
                vehicle_id=relay.vehicle_id,
                reason=f"relay for lost member {m.vehicle_id}",
                parameters={
                    "x": round(mid_x, 2),
                    "y": round(mid_y, 2),
                    "z": round(mid_z, 2),
                    "for_vehicle": m.vehicle_id,
                    "distance_to_lost_m": round(dist, 2),
                },
            ))
        return actions

    # ------------------------------------------------------------------
    # Rule 3 — effector freeze
    # ------------------------------------------------------------------
    def _effector_freeze(
        self,
        fleet: Fleet,
        telemetry: Dict[str, Dict[str, Any]],
        effector_events: List[Dict[str, Any]],
        now: float,
    ) -> List[PolicyAction]:
        actions: List[PolicyAction] = []
        if not effector_events:
            return actions

        recent = [
            e for e in effector_events
            if (now - float(e.get("timestamp", 0.0))) <= self.effector_freeze_window_s
        ]
        if not recent:
            return actions

        frozen: set = set()
        for ev in recent:
            origin_vid = ev.get("vehicle_id")
            if not origin_vid:
                continue
            origin_pos = (telemetry.get(origin_vid) or {}).get("position") or {}
            if not origin_pos:
                continue

            for m in fleet.members:
                if m.vehicle_id == origin_vid or m.vehicle_id in frozen:
                    continue
                pos = (telemetry.get(m.vehicle_id) or {}).get("position") or {}
                if not pos:
                    continue
                d = self._dist(origin_pos, pos)
                if d <= self.effector_freeze_radius_m:
                    actions.append(PolicyAction(
                        kind="hold_position",
                        vehicle_id=m.vehicle_id,
                        reason=f"effector freeze from {origin_vid}",
                        parameters={
                            "effector_id": ev.get("effector_id"),
                            "origin_vehicle": origin_vid,
                            "distance_m": round(d, 2),
                        },
                    ))
                    frozen.add(m.vehicle_id)
        return actions

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _is_healthy(
        self,
        vid: str,
        telemetry: Dict[str, Dict[str, Any]],
        comms_last_seen: Dict[str, float],
        now: float,
    ) -> bool:
        t = telemetry.get(vid)
        if t is None:
            return False
        if t.get("status") == "failed":
            return False
        last = float(comms_last_seen.get(vid, 0.0))
        if now - last > self.comms_timeout_s:
            return False
        return True

    def _battery(self, vid: str, telemetry: Dict[str, Dict[str, Any]]) -> float:
        t = telemetry.get(vid) or {}
        return float(t.get("battery", 0.0))

    @staticmethod
    def _dist(a: Dict[str, float], b: Dict[str, float]) -> float:
        return math.sqrt(
            (float(a.get("x", 0)) - float(b.get("x", 0))) ** 2
            + (float(a.get("y", 0)) - float(b.get("y", 0))) ** 2
            + (float(a.get("z", 0)) - float(b.get("z", 0))) ** 2
        )
