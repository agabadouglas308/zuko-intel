"""
Track — a persistent object being tracked across multiple detections.

A Track is created when a PerceptionEvent arrives that doesn't match
any existing track. Subsequent events that are close in space and
time get associated to it, merging detections from different sensors
into one coherent object.

State:
    NEW         first detection, unconfirmed
    TRACKING    has been seen enough times to trust
    LOST        no recent detections; may still be active
    ENGAGED     a response mission is currently assigned
    RESOLVED    neutralized, departed, or otherwise closed
    DISMISSED   operator marked as not worth pursuing
"""
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class TrackStatus(str, Enum):
    NEW = "new"
    TRACKING = "tracking"
    LOST = "lost"
    ENGAGED = "engaged"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


# Statuses that are still "live" — eligible for new associations
ACTIVE_STATUSES = {TrackStatus.NEW.value, TrackStatus.TRACKING.value, TrackStatus.ENGAGED.value}


@dataclass
class Track:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    object_class: str = "unknown"
    status: str = TrackStatus.NEW.value

    first_seen: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    update_count: int = 0

    # Aggregate threat — updated by the ranking service
    threat_level: str = "unknown"
    threat_score: float = 0.0

    # Latest known state
    lat: Optional[float] = None
    lng: Optional[float] = None
    alt_msl: Optional[float] = None
    local_x: Optional[float] = None
    local_y: Optional[float] = None
    local_z: Optional[float] = None
    heading_deg: Optional[float] = None
    speed_mps: Optional[float] = None

    # Aggregate confidence — max of contributing events
    confidence: float = 0.0

    # Correlations
    event_ids: List[str] = field(default_factory=list)
    sensor_ids: List[str] = field(default_factory=list)
    mission_id: Optional[str] = None
    decision_id: Optional[str] = None

    # Ranking metadata (populated by ThreatRankingService)
    rank_score: float = 0.0
    rank_reasons: List[str] = field(default_factory=list)

    # Free-form
    track_metadata: Dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------
    # Lifecycle helpers
    # ------------------------------------------------------------------
    def touch(self, event: Dict[str, Any]) -> None:
        """Fold a new event into this track."""
        self.last_seen = event.get("timestamp", time.time())
        self.update_count += 1

        # Update latest position — prefer whichever sensor reported most recently
        for k in ("lat", "lng", "alt_msl", "local_x", "local_y", "local_z",
                  "heading_deg", "speed_mps"):
            v = event.get(k)
            if v is not None:
                setattr(self, k, v)

        # Aggregate confidence — take the max (best evidence wins)
        conf = float(event.get("confidence", 0.0))
        if conf > self.confidence:
            self.confidence = conf

        # Threat — take the max threat_score, and the corresponding level
        ev_score = float(event.get("threat_score") or 0.0)
        if ev_score >= self.threat_score:
            self.threat_score = ev_score
            self.threat_level = event.get("threat_level") or self.threat_level

        # Track contributing ids (deduplicated)
        eid = event.get("id")
        if eid and eid not in self.event_ids:
            self.event_ids.append(eid)
        sid = event.get("sensor_id")
        if sid and sid not in self.sensor_ids:
            self.sensor_ids.append(sid)

    def is_active(self) -> bool:
        return self.status in ACTIVE_STATUSES

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Track":
        return cls(
            id=str(data.get("id") or uuid.uuid4()),
            object_class=str(data.get("object_class", "unknown")),
            status=str(data.get("status", TrackStatus.NEW.value)),
            first_seen=float(data.get("first_seen", time.time())),
            last_seen=float(data.get("last_seen", time.time())),
            update_count=int(data.get("update_count", 0)),
            threat_level=str(data.get("threat_level", "unknown")),
            threat_score=float(data.get("threat_score", 0.0)),
            lat=data.get("lat"),
            lng=data.get("lng"),
            alt_msl=data.get("alt_msl"),
            local_x=data.get("local_x"),
            local_y=data.get("local_y"),
            local_z=data.get("local_z"),
            heading_deg=data.get("heading_deg"),
            speed_mps=data.get("speed_mps"),
            confidence=float(data.get("confidence", 0.0)),
            event_ids=list(data.get("event_ids") or []),
            sensor_ids=list(data.get("sensor_ids") or []),
            mission_id=data.get("mission_id"),
            decision_id=data.get("decision_id"),
            rank_score=float(data.get("rank_score", 0.0)),
            rank_reasons=list(data.get("rank_reasons") or []),
            track_metadata=dict(data.get("track_metadata") or {}),
        )
