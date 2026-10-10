"""
Phase 9.1/9.2 — track model, association, ranking.
"""
import time
import uuid

import pytest

from src.tracks import (
    Track,
    TrackStatus,
    TrackAssociationService,
    ThreatRankingService,
)


# ---------------------------------------------------------------------------
# Track model
# ---------------------------------------------------------------------------

def test_track_touch_updates_position_and_confidence():
    t = Track(object_class="drone")
    t.touch({
        "id": "e1", "timestamp": time.time(),
        "confidence": 0.7, "lat": 51.5, "lng": -0.12,
        "threat_score": 0.4, "threat_level": "unknown",
        "sensor_id": "cam-1",
    })
    assert t.update_count == 1
    assert t.confidence == 0.7
    assert t.lat == 51.5
    assert t.threat_score == 0.4
    assert "e1" in t.event_ids
    assert "cam-1" in t.sensor_ids


def test_track_touch_takes_max_confidence():
    t = Track(object_class="drone")
    t.touch({"id": "e1", "confidence": 0.5, "sensor_id": "s1"})
    t.touch({"id": "e2", "confidence": 0.9, "sensor_id": "s2"})
    assert t.confidence == 0.9
    assert len(t.sensor_ids) == 2
    assert t.update_count == 2


def test_track_roundtrip():
    t = Track(object_class="vehicle")
    t.touch({"id": "e1", "confidence": 0.6, "lat": 1.0, "lng": 2.0})
    d = t.to_dict()
    t2 = Track.from_dict(d)
    assert t2.id == t.id
    assert t2.object_class == "vehicle"
    assert t2.lat == 1.0


# ---------------------------------------------------------------------------
# Association
# ---------------------------------------------------------------------------

def _ev(obj="drone", lat=51.5, lng=-0.12, ts=None, conf=0.8, sid="s1"):
    return {
        "id": str(uuid.uuid4()),
        "timestamp": ts or time.time(),
        "object_class": obj,
        "confidence": conf,
        "lat": lat, "lng": lng,
        "sensor_id": sid,
    }


def test_association_no_match_starts_new():
    svc = TrackAssociationService(radius_m=50, window_s=30)
    t = Track(object_class="drone")
    t.touch(_ev(lat=51.5, lng=-0.12))
    # New event 500m away
    match = svc.find_match(_ev(lat=51.505, lng=-0.12), [t])
    assert match is None


def test_association_matches_nearby():
    svc = TrackAssociationService(radius_m=50, window_s=30)
    t = Track(object_class="drone")
    t.touch(_ev(lat=51.5, lng=-0.12))
    # 10m away, same class
    ev = _ev(lat=51.5001, lng=-0.12)
    match = svc.find_match(ev, [t])
    assert match is t


def test_association_requires_same_class():
    svc = TrackAssociationService()
    t = Track(object_class="drone")
    t.touch(_ev(lat=51.5, lng=-0.12))
    ev = _ev(obj="person", lat=51.5001, lng=-0.12)
    match = svc.find_match(ev, [t])
    assert match is None


def test_association_respects_time_window():
    svc = TrackAssociationService(radius_m=50, window_s=5)
    old_ts = time.time() - 100
    t = Track(object_class="drone")
    t.touch(_ev(ts=old_ts, lat=51.5, lng=-0.12))
    match = svc.find_match(_ev(lat=51.5001, lng=-0.12), [t])
    assert match is None


def test_association_picks_nearest_of_multiple():
    svc = TrackAssociationService(radius_m=100)
    t1 = Track(object_class="drone"); t1.touch(_ev(lat=51.5, lng=-0.12))
    t2 = Track(object_class="drone"); t2.touch(_ev(lat=51.5005, lng=-0.12))
    match = svc.find_match(_ev(lat=51.5004, lng=-0.12), [t1, t2])
    # t2 is closer
    assert match is t2


# ---------------------------------------------------------------------------
# Ranking
# ---------------------------------------------------------------------------

def test_ranking_high_severity_high_score():
    svc = ThreatRankingService()
    t = Track(object_class="drone")
    t.threat_score = 0.95
    t.touch({"id": "e1", "confidence": 0.9, "sensor_id": "s1"})
    svc.rank(t)
    assert t.rank_score > 0.4
    assert any("critical" in r for r in t.rank_reasons)


def test_ranking_zero_severity_low_score():
    svc = ThreatRankingService()
    t = Track(object_class="person")
    t.threat_score = 0.05
    t.touch({"id": "e1", "confidence": 0.5, "sensor_id": "s1"})
    svc.rank(t)
    assert t.rank_score < 0.4


def test_ranking_multi_sensor_boost():
    svc = ThreatRankingService()
    t = Track(object_class="drone")
    t.threat_score = 0.5
    t.touch({"id": "e1", "sensor_id": "s1"})
    t.touch({"id": "e2", "sensor_id": "s2"})
    t.touch({"id": "e3", "sensor_id": "s3"})
    svc.rank(t)
    assert any("multiple sensors" in r for r in t.rank_reasons)


def test_ranking_persistence_boost():
    svc = ThreatRankingService()
    t = Track(object_class="drone")
    t.threat_score = 0.3
    for i in range(15):
        t.touch({"id": f"e{i}", "sensor_id": "s1"})
    svc.rank(t)
    assert any("persistent" in r for r in t.rank_reasons)


def test_ranking_rank_many_sorts():
    svc = ThreatRankingService()
    t_low = Track(object_class="person")
    t_low.threat_score = 0.1
    t_low.touch({"id": "e1", "sensor_id": "s1"})
    t_high = Track(object_class="drone")
    t_high.threat_score = 0.95
    t_high.touch({"id": "e2", "sensor_id": "s1"})
    ranked = svc.rank_many([t_low, t_high])
    assert ranked[0] is t_high
    assert ranked[1] is t_low
