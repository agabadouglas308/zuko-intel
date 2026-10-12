"""
PerceptionService — the lifecycle owner of every detection.

Responsibilities:
- Accept a detection (from any sensor, simulated or real)
- Persist a PerceptionEvent
- Manage its lifecycle (new -> tracking -> lost -> resolved / dismissed / escalated)
- Correlate events with missions and vehicles
- Attach threat classification (Phase 2 will populate this)

This service is pure. It does not call any HTTP endpoint, does not run
any ML model, and does not know about missions or vehicles beyond their
IDs. That separation is deliberate: the perception layer produces facts
about the world; the understanding layer assigns meaning.
"""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.models import PerceptionEvent
from backend.services.understanding_service import understanding_service
from src.util.time import utcnow


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

VALID_SENSOR_TYPES = {"camera", "thermal", "lidar", "acoustic", "radar", "rf"}

VALID_STATUSES = {"new", "tracking", "lost", "resolved", "dismissed", "escalated"}

VALID_THREAT_LEVELS = {"unknown", "benign", "suspicious", "hostile"}

# Reasonable defaults
DEFAULT_CONFIDENCE = 0.5
MAX_CONFIDENCE = 1.0
MIN_CONFIDENCE = 0.0


class PerceptionServiceError(Exception):
    """Raised for invalid input to the PerceptionService."""


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

class PerceptionService:
    def __init__(self):
        pass

    # ------------------------------------------------------------------
    # Ingestion
    # ------------------------------------------------------------------
    def ingest(
        self,
        db: Session,
        sensor_id: str,
        sensor_type: str,
        object_class: str,
        confidence: float,
        local_x: Optional[float] = None,
        local_y: Optional[float] = None,
        local_z: Optional[float] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        alt_msl: Optional[float] = None,
        heading_deg: Optional[float] = None,
        speed_mps: Optional[float] = None,
        details: Optional[Dict[str, Any]] = None,
        vehicle_id: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
        created_by: Optional[str] = None,
    ) -> PerceptionEvent:
        """Create a new PerceptionEvent and persist it."""
        if sensor_type not in VALID_SENSOR_TYPES:
            raise PerceptionServiceError(
                f"Invalid sensor_type '{sensor_type}'. "
                f"Must be one of: {sorted(VALID_SENSOR_TYPES)}"
            )
        if not sensor_id:
            raise PerceptionServiceError("sensor_id is required")
        if not object_class:
            raise PerceptionServiceError("object_class is required")
        if confidence < MIN_CONFIDENCE or confidence > MAX_CONFIDENCE:
            raise PerceptionServiceError(
                f"confidence must be between {MIN_CONFIDENCE} and {MAX_CONFIDENCE}"
            )

        event = PerceptionEvent(
            sensor_id=sensor_id,
            sensor_type=sensor_type,
            object_class=object_class,
            confidence=float(confidence),
            local_x=local_x,
            local_y=local_y,
            local_z=local_z,
            lat=lat,
            lng=lng,
            alt_msl=alt_msl,
            heading_deg=heading_deg,
            speed_mps=speed_mps,
            status="new",
            threat_level="unknown",
            details=details or {},
            vehicle_id=vehicle_id,
            created_by=created_by or "system",
        )
        # Auto-classify using the Understanding service
        try:
            assessment = understanding_service.assess(event, context=context)
            event.threat_level = assessment["threat_level"]
            event.threat_score = assessment["threat_score"]
            # Store the reasoning in details so the operator can see why
            d = dict(event.details or {})
            d["threat_reasons"] = assessment["reasons"]
            d["requires_operator_attention"] = assessment["requires_operator_attention"]
            # Preserve the context used for scoring so the decision
            # chain is reproducible later.
            d["assessment_context"] = context or {}
            event.details = d
        except Exception:
            # Understanding is best-effort at ingest time. It can be re-run later.
            pass

        db.add(event)
        db.commit()
        db.refresh(event)

        # Phase 9 — associate with a track (create or update).
        # Deferred import to avoid a circular dependency at module load.
        try:
            from backend.services.track_service import track_service
            track_service.associate({
                "id": event.id,
                "timestamp": event.timestamp.timestamp() if event.timestamp else None,
                "object_class": event.object_class,
                "confidence": event.confidence,
                "threat_level": event.threat_level,
                "threat_score": event.threat_score,
                "lat": event.lat, "lng": event.lng, "alt_msl": event.alt_msl,
                "local_x": event.local_x, "local_y": event.local_y, "local_z": event.local_z,
                "heading_deg": event.heading_deg, "speed_mps": event.speed_mps,
                "sensor_id": event.sensor_id,
            })
        except Exception:
            import logging
            logging.getLogger("perception.service").exception(
                "Track association failed for event %s", event.id,
            )

        return event

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def update_status(
        self,
        db: Session,
        event_id: str,
        new_status: str,
    ) -> PerceptionEvent:
        """Transition a PerceptionEvent to a new lifecycle state."""
        if new_status not in VALID_STATUSES:
            raise PerceptionServiceError(
                f"Invalid status '{new_status}'. "
                f"Must be one of: {sorted(VALID_STATUSES)}"
            )
        event = db.query(PerceptionEvent).filter(PerceptionEvent.id == event_id).first()
        if not event:
            raise PerceptionServiceError(f"Event {event_id} not found")
        event.status = new_status
        db.commit()
        db.refresh(event)
        return event

    def set_threat(
        self,
        db: Session,
        event_id: str,
        threat_level: str,
        threat_score: Optional[float] = None,
    ) -> PerceptionEvent:
        """Attach a threat classification. Called by the Understanding layer."""
        if threat_level not in VALID_THREAT_LEVELS:
            raise PerceptionServiceError(
                f"Invalid threat_level '{threat_level}'. "
                f"Must be one of: {sorted(VALID_THREAT_LEVELS)}"
            )
        if threat_score is not None and (threat_score < 0.0 or threat_score > 1.0):
            raise PerceptionServiceError("threat_score must be between 0.0 and 1.0")

        event = db.query(PerceptionEvent).filter(PerceptionEvent.id == event_id).first()
        if not event:
            raise PerceptionServiceError(f"Event {event_id} not found")
        event.threat_level = threat_level
        if threat_score is not None:
            event.threat_score = float(threat_score)
        db.commit()
        db.refresh(event)
        return event

    def link_to_mission(
        self,
        db: Session,
        event_id: str,
        mission_id: str,
    ) -> PerceptionEvent:
        """Correlate an event with a mission."""
        event = db.query(PerceptionEvent).filter(PerceptionEvent.id == event_id).first()
        if not event:
            raise PerceptionServiceError(f"Event {event_id} not found")
        event.mission_id = mission_id
        db.commit()
        db.refresh(event)
        return event

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    def get(self, db: Session, event_id: str) -> Optional[PerceptionEvent]:
        return db.query(PerceptionEvent).filter(PerceptionEvent.id == event_id).first()

    def list_events(
        self,
        db: Session,
        status: Optional[str] = None,
        sensor_id: Optional[str] = None,
        sensor_type: Optional[str] = None,
        object_class: Optional[str] = None,
        mission_id: Optional[str] = None,
        threat_level: Optional[str] = None,
        since_minutes: Optional[int] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Return a paginated list of events matching the filters."""
        q = db.query(PerceptionEvent)

        if status:
            q = q.filter(PerceptionEvent.status == status)
        if sensor_id:
            q = q.filter(PerceptionEvent.sensor_id == sensor_id)
        if sensor_type:
            q = q.filter(PerceptionEvent.sensor_type == sensor_type)
        if object_class:
            q = q.filter(PerceptionEvent.object_class == object_class)
        if mission_id:
            q = q.filter(PerceptionEvent.mission_id == mission_id)
        if threat_level:
            q = q.filter(PerceptionEvent.threat_level == threat_level)
        if since_minutes:
            cutoff = utcnow() - timedelta(minutes=since_minutes)
            q = q.filter(PerceptionEvent.timestamp >= cutoff)

        total = q.count()
        rows = (
            q.order_by(PerceptionEvent.timestamp.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )

        return {
            "items": rows,
            "pagination": {
                "total": total,
                "limit": limit,
                "offset": offset,
                "has_more": offset + limit < total,
            },
        }

    def active_events(self, db: Session) -> List[PerceptionEvent]:
        """Return all events still considered active (new / tracking / escalated)."""
        return (
            db.query(PerceptionEvent)
            .filter(PerceptionEvent.status.in_(["new", "tracking", "escalated"]))
            .order_by(PerceptionEvent.timestamp.desc())
            .all()
        )

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------
    @staticmethod
    def to_dict(event: PerceptionEvent) -> Dict[str, Any]:
        return {
            "id": event.id,
            "timestamp": event.timestamp.isoformat() if event.timestamp else None,
            "sensor_id": event.sensor_id,
            "sensor_type": event.sensor_type,
            "object_class": event.object_class,
            "confidence": event.confidence,
            "position": {
                "local_x": event.local_x,
                "local_y": event.local_y,
                "local_z": event.local_z,
                "lat": event.lat,
                "lng": event.lng,
                "alt_msl": event.alt_msl,
            },
            "motion": {
                "heading_deg": event.heading_deg,
                "speed_mps": event.speed_mps,
            },
            "status": event.status,
            "threat_level": event.threat_level,
            "threat_score": event.threat_score,
            "details": event.details,
            "mission_id": event.mission_id,
            "vehicle_id": event.vehicle_id,
            "created_by": event.created_by,
        }


perception_service = PerceptionService()
