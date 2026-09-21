"""
Shared geographic origin service.

One origin per process. The simulator's local (north, east, up) frame maps
to this real-world lat/lng/alt_msl. Changing the origin at runtime affects
all subsequent telemetry and mission coordinates.
"""

import math
from threading import Lock
from typing import Dict, Tuple

from backend.config import settings

METERS_PER_DEG_LAT = 111320.0


class GeoService:
    def __init__(self):
        self._lock = Lock()
        self._lat = settings.SIM_ORIGIN_LAT
        self._lng = settings.SIM_ORIGIN_LNG
        self._alt_msl = settings.SIM_ORIGIN_ALT_MSL

    def get(self) -> Tuple[float, float, float]:
        with self._lock:
            return self._lat, self._lng, self._alt_msl

    def set(self, lat: float, lng: float, alt_msl: float = 0.0):
        with self._lock:
            self._lat = lat
            self._lng = lng
            self._alt_msl = alt_msl

    def local_to_global(self, north_m: float, east_m: float, up_m: float) -> Dict[str, float]:
        """
        Simulator frame:
          x = east (m)
          y = north (m)
          z = up (m AGL)

        Arguments:
          north_m  → sim y
          east_m   → sim x
          up_m     → sim z
        """
        lat0, lng0, alt0 = self.get()
        lat = lat0 + north_m / METERS_PER_DEG_LAT
        lng = lng0 + east_m / (METERS_PER_DEG_LAT * math.cos(math.radians(lat0)))
        alt = alt0 + up_m
        return {"lat": lat, "lng": lng, "alt_msl": alt}

    def global_to_local(self, lat: float, lng: float, alt_msl: float) -> Dict[str, float]:
        lat0, lng0, alt0 = self.get()
        north = (lat - lat0) * METERS_PER_DEG_LAT
        east = (lng - lng0) * METERS_PER_DEG_LAT * math.cos(math.radians(lat0))
        up = alt_msl - alt0
        return {"x": east, "y": north, "z": up}

    def haversine_m(self, lat1: float, lng1: float, lat2: float, lng2: float) -> float:
        """Distance in meters between two lat/lng points."""
        R = 6371000.0
        phi1 = math.radians(lat1)
        phi2 = math.radians(lat2)
        dphi = math.radians(lat2 - lat1)
        dlam = math.radians(lng2 - lng1)
        a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
        return 2 * R * math.asin(math.sqrt(a))

    def info(self) -> Dict[str, float]:
        lat, lng, alt = self.get()
        return {"lat": lat, "lng": lng, "alt_msl": alt}


geo_service = GeoService()
