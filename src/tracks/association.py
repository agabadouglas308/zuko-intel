"""
TrackAssociationService — decides which track (if any) a new
PerceptionEvent belongs to.

Association rules (all must pass):
    - same object_class
    - within `radius_m` of the track's last known position
    - within `window_s` of the track's last_seen
    - track is in an active status

When multiple tracks match, the nearest one wins. When no track
matches, the caller creates a new one.

This is deliberately simple. Real multi-target trackers use JPDA,
MHT, or IMM. This gets us 90% of the value with 1% of the code.
The interface is the same, so a richer tracker can slot in later.
"""
import math
import time
from typing import Dict, List, Optional

from src.tracks.track import Track, ACTIVE_STATUSES


class TrackAssociationService:
    def __init__(
        self,
        radius_m: float = 50.0,
        window_s: float = 30.0,
    ):
        self.radius_m = radius_m
        self.window_s = window_s

    def find_match(
        self,
        event: Dict,
        tracks: List[Track],
        now: Optional[float] = None,
    ) -> Optional[Track]:
        """
        Return the best matching track, or None if the event starts a
        new one.
        """
        now = now if now is not None else time.time()
        obj_class = (event.get("object_class") or "unknown").lower()

        ev_pos = self._extract_position(event)
        if ev_pos is None:
            # No position — cannot associate spatially. Fall back to
            # "closest in time and same class".
            candidates = [
                t for t in tracks
                if t.is_active()
                and t.object_class.lower() == obj_class
                and (now - t.last_seen) <= self.window_s
                and self._track_has_no_position(t)
            ]
            if not candidates:
                return None
            candidates.sort(key=lambda t: -(t.last_seen))
            return candidates[0]

        matches = []
        for t in tracks:
            if not t.is_active():
                continue
            if t.object_class.lower() != obj_class:
                continue
            if (now - t.last_seen) > self.window_s:
                continue
            t_pos = self._extract_position_track(t)
            if t_pos is None:
                # Track has no position — allow association by class + time
                matches.append((t, 1e9))
                continue
            d = self._haversine_m(ev_pos[0], ev_pos[1], t_pos[0], t_pos[1])
            if d <= self.radius_m:
                matches.append((t, d))

        if not matches:
            return None

        # Nearest wins
        matches.sort(key=lambda x: x[1])
        return matches[0][0]

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    @staticmethod
    def _extract_position(event: Dict):
        lat = event.get("lat")
        lng = event.get("lng")
        if lat is None or lng is None:
            return None
        return (float(lat), float(lng))

    @staticmethod
    def _extract_position_track(t: Track):
        if t.lat is None or t.lng is None:
            return None
        return (float(t.lat), float(t.lng))

    @staticmethod
    def _track_has_no_position(t: Track) -> bool:
        return t.lat is None or t.lng is None

    @staticmethod
    def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
        R = 6371000.0
        p1 = math.radians(lat1)
        p2 = math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lng2 - lng1)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 2 * R * math.asin(math.sqrt(a))
