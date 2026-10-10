"""
CommsLossPolicy — what a vehicle does when it loses ground link.

Declared per fleet. Enforced by the swarm policy engine when
comms_last_seen[vehicle_id] falls behind now() by more than
timeout_s.

Actions:
    continue  — do nothing (vehicle keeps executing its plan)
    hold      — freeze in place (hover / stop)
    rtl       — return to launch
    land      — land immediately

The default action is `continue`, so an undeclared policy is a no-op.
"""
from dataclasses import asdict, dataclass
from typing import Any, Dict


VALID_ACTIONS = {"continue", "hold", "rtl", "land"}


@dataclass
class CommsLossPolicy:
    timeout_s: float = 10.0
    action: str = "continue"

    def is_noop(self) -> bool:
        return self.action == "continue"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CommsLossPolicy":
        action = str(data.get("action", "continue")).lower()
        if action not in VALID_ACTIONS:
            action = "continue"
        return cls(
            timeout_s=float(data.get("timeout_s", 10.0)),
            action=action,
        )
