"""
C2Event — the normalized envelope pushed to an external command-and-control
system.

This is what a ministry's C2 receives from ZukoIntel. It carries enough
context to be useful in an operations picture without exposing internal
implementation details.

Severity semantics:
    info      routine mission flow (task_start, task_end, plan_validated)
    warning   something needs attention (constraint_violation, comms_loss)
    critical  something requires immediate decision (mission_failed, failsafe)
"""
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


SEVERITY_INFO = "info"
SEVERITY_WARNING = "warning"
SEVERITY_CRITICAL = "critical"
VALID_SEVERITIES = {SEVERITY_INFO, SEVERITY_WARNING, SEVERITY_CRITICAL}


# Event types → severity mapping. Conservative: default is info.
_CRITICAL_EVENTS = {
    "mission_failed",
    "mission_aborted",
    "mission_denied",
    "failsafe_triggered",
    "vehicle_failure",
    "comms_loss_rtl",
    "comms_loss_land",
    "kinetic_intercept",
}
_WARNING_EVENTS = {
    "constraint_violation",
    "comms_loss_hold",
    "reallocation_executed",
    "vehicle_handoff",
    "fleet_deconfliction",
    "effector_fired",
    "llm_advice",
}


def severity_for(event_type: str) -> str:
    et = (event_type or "").lower()
    if et in _CRITICAL_EVENTS:
        return SEVERITY_CRITICAL
    if et in _WARNING_EVENTS:
        return SEVERITY_WARNING
    return SEVERITY_INFO


@dataclass
class C2Event:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    ts: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    mission_id: Optional[str] = None
    event_type: str = "unknown"
    actor: Optional[str] = None
    vehicle_ids: List[str] = field(default_factory=list)
    severity: str = SEVERITY_INFO
    summary: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_mission_event(
        cls,
        mission_id: Optional[str],
        event_type: str,
        actor: Optional[str],
        details: Optional[Dict[str, Any]],
    ) -> "C2Event":
        details = details or {}
        # Pull vehicle_ids out of the payload if present (common across
        # several event types: fleet_allocated, task_start, etc.)
        vids: List[str] = []
        for key in ("vehicle_ids", "vehicle_id"):
            v = details.get(key)
            if isinstance(v, list):
                vids.extend(str(x) for x in v)
            elif isinstance(v, str):
                vids.append(v)
        # Dedup, preserve order
        seen = set()
        vids = [v for v in vids if not (v in seen or seen.add(v))]

        return cls(
            mission_id=mission_id,
            event_type=event_type,
            actor=actor,
            vehicle_ids=vids,
            severity=severity_for(event_type),
            summary=f"{event_type} — mission {mission_id or 'unknown'}",
            payload=details,
        )
