"""
ThreatRankingService — produces a composite score for every track.

The score is a weighted sum of independent signals, all normalized
to [0, 1]:

    severity     — the track's own threat_score (0-1), from Understanding
    proximity    — closer to the site origin → higher
    recency      — recently seen → higher
    persistence  — seen many times → higher (confidence via repetition)
    multi_sensor — seen by more distinct sensors → higher

Default weights sum to 1.0:
    severity:     0.45
    proximity:    0.20
    recency:      0.10
    persistence:  0.15
    multi_sensor: 0.10

The rank_reasons list is human-readable. It's what the operator sees
next to the score: "why is this track ranked 1st?"
"""
import math
import time
from typing import List, Optional

from src.tracks.track import Track


class ThreatRankingService:
    W_SEVERITY = 0.45
    W_PROXIMITY = 0.20
    W_RECENCY = 0.10
    W_PERSISTENCE = 0.15
    W_MULTI_SENSOR = 0.10

    # Reference scales
    PROXIMITY_MAX_M = 1000.0     # tracks beyond this get proximity 0
    RECENCY_HALF_LIFE_S = 60.0   # recency halves every minute
    PERSISTENCE_SATURATION = 10  # 10+ updates saturates persistence
    MULTI_SENSOR_SATURATION = 3  # 3+ sensors saturates multi-sensor

    def __init__(self, origin_lat: float = 0.0, origin_lng: float = 0.0):
        self.origin_lat = origin_lat
        self.origin_lng = origin_lng

    def rank(self, track: Track, now: Optional[float] = None) -> None:
        """Compute rank_score and rank_reasons in place."""
        now = now if now is not None else time.time()
        reasons: List[str] = []

        # ----- severity -----
        severity = max(0.0, min(1.0, float(track.threat_score)))
        if severity >= 0.8:
            reasons.append(f"critical threat ({severity:.2f})")
        elif severity >= 0.5:
            reasons.append(f"suspicious threat ({severity:.2f})")

        # ----- proximity -----
        proximity = 0.0
        if track.lat is not None and track.lng is not None and (self.origin_lat or self.origin_lng):
            d = self._haversine_m(self.origin_lat, self.origin_lng, track.lat, track.lng)
            proximity = max(0.0, 1.0 - d / self.PROXIMITY_MAX_M)
            if d < 200:
                reasons.append(f"very close to origin ({d:.0f} m)")
            elif d < 500:
                reasons.append(f"within 500 m ({d:.0f} m)")

        # ----- recency -----
        age = max(0.0, now - track.last_seen)
        recency = math.pow(0.5, age / self.RECENCY_HALF_LIFE_S)
        if age < 5:
            reasons.append("fresh detection")

        # ----- persistence -----
        persistence = min(1.0, track.update_count / self.PERSISTENCE_SATURATION)
        if track.update_count >= self.PERSISTENCE_SATURATION:
            reasons.append(f"persistent ({track.update_count} updates)")

        # ----- multi-sensor -----
        multi_sensor = min(1.0, len(track.sensor_ids) / self.MULTI_SENSOR_SATURATION)
        if len(track.sensor_ids) >= 2:
            reasons.append(f"multiple sensors ({len(track.sensor_ids)})")

        score = (
            self.W_SEVERITY * severity
            + self.W_PROXIMITY * proximity
            + self.W_RECENCY * recency
            + self.W_PERSISTENCE * persistence
            + self.W_MULTI_SENSOR * multi_sensor
        )

        track.rank_score = round(score, 4)
        track.rank_reasons = reasons

    def rank_many(self, tracks: List[Track], now: Optional[float] = None) -> List[Track]:
        """Rank all tracks and return them sorted by rank_score desc."""
        now = now if now is not None else time.time()
        for t in tracks:
            self.rank(t, now=now)
        return sorted(tracks, key=lambda t: -t.rank_score)

    @staticmethod
    def _haversine_m(lat1, lng1, lat2, lng2):
        R = 6371000.0
        p1 = math.radians(lat1)
        p2 = math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lng2 - lng1)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 2 * R * math.asin(math.sqrt(a))
