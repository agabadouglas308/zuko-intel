"""
TrackRegistry — in-memory cache of live tracks, with DB backing.
"""
import logging
import threading
from typing import Dict, List, Optional

from src.tracks.track import Track

logger = logging.getLogger("tracks.registry")


class TrackRegistry:
    def __init__(self):
        self._tracks: Dict[str, Track] = {}
        self._lock = threading.Lock()

    def register(self, track: Track) -> None:
        with self._lock:
            self._tracks[track.id] = track

    def unregister(self, track_id: str) -> bool:
        with self._lock:
            return self._tracks.pop(track_id, None) is not None

    def get(self, track_id: str) -> Optional[Track]:
        return self._tracks.get(track_id)

    def all(self) -> List[Track]:
        return list(self._tracks.values())

    def active(self) -> List[Track]:
        return [t for t in self._tracks.values() if t.is_active()]

    def clear(self) -> None:
        with self._lock:
            self._tracks.clear()


track_registry = TrackRegistry()
