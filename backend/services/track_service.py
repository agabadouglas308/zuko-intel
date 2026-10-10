"""
TrackService — persistence + lifecycle for Tracks.

Responsibilities:
  - associate(perception_event) → update or create a Track
  - read / list tracks
  - transition status
  - age out lost tracks (called periodically by the watcher)
"""
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import TrackModel
from src.tracks import (
    Track,
    TrackStatus,
    ACTIVE_STATUSES,
    TrackAssociationService,
    ThreatRankingService,
    track_registry,
)

logger = logging.getLogger("tracks.service")


class TrackService:
    def __init__(self):
        self.association = TrackAssociationService(radius_m=50.0, window_s=30.0)
        # Ranking origin defaults to the sim origin (London). Updated
        # from geo_service at first use.
        self.ranking = ThreatRankingService(origin_lat=51.5074, origin_lng=-0.1278)
        self.lost_timeout_s = 60.0

    # ------------------------------------------------------------------
    # Association (called by PerceptionService.ingest)
    # ------------------------------------------------------------------
    def associate(self, event: Dict[str, Any]) -> Track:
        """
        Given a freshly-persisted PerceptionEvent dict, associate it to
        an existing track or create a new one.
        """
        # Try to update the origin from the backend geo service
        try:
            from backend.services.geo_service import geo_service
            lat0, lng0, _ = geo_service.get()
            self.ranking.origin_lat = lat0
            self.ranking.origin_lng = lng0
        except Exception:
            pass

        candidates = [t for t in track_registry.all() if t.is_active()]
        match = self.association.find_match(event, candidates)

        if match is None:
            t = Track(
                object_class=str(event.get("object_class") or "unknown"),
                status=TrackStatus.NEW.value,
                first_seen=float(event.get("timestamp", time.time())),
            )
            t.touch(event)
            self._save(t)
            return t

        match.touch(event)
        # Promote NEW → TRACKING after two distinct updates
        if match.status == TrackStatus.NEW.value and match.update_count >= 2:
            match.status = TrackStatus.TRACKING.value
        self._save(match)
        return match

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------
    def get(self, track_id: str) -> Optional[Track]:
        # Prefer cache
        cached = track_registry.get(track_id)
        if cached is not None:
            return cached
        db = SessionLocal()
        try:
            row = db.query(TrackModel).filter(TrackModel.id == track_id).first()
            if not row:
                return None
            t = self._row_to_track(row)
            track_registry.register(t)
            return t
        finally:
            db.close()

    def list_tracks(
        self,
        status: Optional[str] = None,
        object_class: Optional[str] = None,
        limit: int = 100,
        ranked: bool = True,
        since_minutes: Optional[int] = None,
    ) -> List[Track]:
        """
        Query tracks. By default, filters to active and ranks by score.
        """
        db = SessionLocal()
        try:
            q = db.query(TrackModel)
            if status:
                q = q.filter(TrackModel.status == status)
            else:
                # Default view: active tracks (new/tracking/engaged) PLUS
                # lost. "Where did the target go" is a real operational
                # question — LOST tracks still carry the last known
                # position and are worth showing. Resolved and dismissed
                # stay hidden unless explicitly requested.
                default_statuses = list(ACTIVE_STATUSES) + ["lost"]
                q = q.filter(TrackModel.status.in_(default_statuses))
            if object_class:
                q = q.filter(TrackModel.object_class == object_class)

            if since_minutes:
                from datetime import datetime as _dt, timezone as _tz, timedelta as _td
                cutoff = _dt.now(_tz.utc) - _td(minutes=since_minutes)
                q = q.filter(TrackModel.last_seen >= cutoff)

            rows = q.order_by(TrackModel.last_seen.desc()).limit(limit).all()
            tracks = [self._row_to_track(r) for r in rows]
        finally:
            db.close()

        if ranked:
            self.ranking.rank_many(tracks)

        return tracks

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def transition(self, track_id: str, new_status: str) -> Optional[Track]:
        if new_status not in {s.value for s in TrackStatus}:
            raise ValueError(f"Invalid status: {new_status}")
        db = SessionLocal()
        try:
            row = db.query(TrackModel).filter(TrackModel.id == track_id).first()
            if not row:
                return None
            row.status = new_status
            db.commit()
            t = self._row_to_track(row)
            track_registry.register(t)
            return t
        finally:
            db.close()

    def age_out_lost(self, now: Optional[float] = None) -> int:
        """
        Transition tracks that haven't been updated in `lost_timeout_s`
        to LOST. Called periodically.
        """
        now = now if now is not None else time.time()
        db = SessionLocal()
        count = 0
        try:
            cutoff = datetime.fromtimestamp(now - self.lost_timeout_s, tz=timezone.utc)
            rows = (
                db.query(TrackModel)
                .filter(TrackModel.status.in_([TrackStatus.NEW.value, TrackStatus.TRACKING.value]))
                .filter(TrackModel.last_seen < cutoff)
                .all()
            )
            for r in rows:
                r.status = TrackStatus.LOST.value
                count += 1
            if count:
                db.commit()
        finally:
            db.close()
        return count

    # ------------------------------------------------------------------
    # Decision chain correlation
    # ------------------------------------------------------------------
    def correlate_chain(self, decision_id: str, event_id: Optional[str] = None,
                        track_id: Optional[str] = None) -> Optional[Track]:
        """
        Link a decision chain to a track. Called from the reactive
        proposer when it starts a chain for an event that already
        belongs to a track.

        Either event_id or track_id must be provided. If event_id is
        provided, the track is found by scanning for that event.
        """
        db = SessionLocal()
        try:
            row = None
            if track_id:
                row = db.query(TrackModel).filter(TrackModel.id == track_id).first()
            elif event_id:
                # JSON containment search — SQLite stores JSON as text,
                # so we filter in Python for portability.
                candidates = (
                    db.query(TrackModel)
                    .filter(TrackModel.event_ids.isnot(None))
                    .all()
                )
                for r in candidates:
                    if event_id in (r.event_ids or []):
                        row = r
                        break
            if row is None:
                return None
            row.decision_id = decision_id
            db.commit()
            t = self._row_to_track(row)
            track_registry.register(t)
            return t
        finally:
            db.close()

    def get_chain_for_track(self, track_id: str):
        """
        Return the decision chain for this track's decision_id, or None.
        Delegates to the decision_audit_service.
        """
        t = self.get(track_id)
        if not t or not t.decision_id:
            return None
        from backend.services.decision_audit_service import decision_audit_service
        db = SessionLocal()
        try:
            nodes = decision_audit_service.get_chain(db, t.decision_id)
            if not nodes:
                return None
            return decision_audit_service.chain_to_dict(nodes)
        finally:
            db.close()

    # ------------------------------------------------------------------
    # Persistence internals
    # ------------------------------------------------------------------
    def _save(self, t: Track) -> None:
        db = SessionLocal()
        try:
            row = db.query(TrackModel).filter(TrackModel.id == t.id).first()
            if row is None:
                row = TrackModel(id=t.id)
                db.add(row)
            row.object_class = t.object_class
            row.status = t.status
            row.first_seen = datetime.fromtimestamp(t.first_seen, tz=timezone.utc)
            row.last_seen = datetime.fromtimestamp(t.last_seen, tz=timezone.utc)
            row.update_count = t.update_count
            row.threat_level = t.threat_level
            row.threat_score = t.threat_score
            row.lat = t.lat
            row.lng = t.lng
            row.alt_msl = t.alt_msl
            row.local_x = t.local_x
            row.local_y = t.local_y
            row.local_z = t.local_z
            row.heading_deg = t.heading_deg
            row.speed_mps = t.speed_mps
            row.confidence = t.confidence
            row.event_ids = list(t.event_ids)
            row.sensor_ids = list(t.sensor_ids)
            row.mission_id = t.mission_id
            row.decision_id = t.decision_id
            row.rank_score = t.rank_score
            row.rank_reasons = list(t.rank_reasons)
            row.track_metadata = t.track_metadata
            db.commit()
        except Exception:
            logger.exception("Failed to persist track %s", t.id)
            db.rollback()
        finally:
            db.close()

        track_registry.register(t)

    @staticmethod
    def _row_to_track(row: TrackModel) -> Track:
        return Track(
            id=row.id,
            object_class=row.object_class,
            status=row.status,
            first_seen=row.first_seen.timestamp() if row.first_seen else time.time(),
            last_seen=row.last_seen.timestamp() if row.last_seen else time.time(),
            update_count=row.update_count or 0,
            threat_level=row.threat_level or "unknown",
            threat_score=row.threat_score or 0.0,
            lat=row.lat, lng=row.lng, alt_msl=row.alt_msl,
            local_x=row.local_x, local_y=row.local_y, local_z=row.local_z,
            heading_deg=row.heading_deg, speed_mps=row.speed_mps,
            confidence=row.confidence or 0.0,
            event_ids=list(row.event_ids or []),
            sensor_ids=list(row.sensor_ids or []),
            mission_id=row.mission_id,
            decision_id=row.decision_id,
            rank_score=row.rank_score or 0.0,
            rank_reasons=list(row.rank_reasons or []),
            track_metadata=dict(row.track_metadata or {}),
        )


track_service = TrackService()
