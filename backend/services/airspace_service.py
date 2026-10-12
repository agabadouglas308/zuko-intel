"""
Airspace service.

Sources:
  - OurAirports CSV (cached locally, filtered to a 50 km radius around origin)
  - OpenSky Network anonymous API (live ADS-B aircraft, polled every 5 min)
  - data/restricted_zones.json (user-editable polygons)

All external calls are cached and fail-soft: if the network is down, the
service returns whatever was cached last, or empty lists.
"""

import asyncio
import csv
import io
import json
import logging
import math
import os
import time
from typing import Dict, List, Optional, Tuple

import httpx

from backend.services.geo_service import geo_service
from src.system.airgap import airgap

logger = logging.getLogger("airspace.service")


AIRPORTS_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
OPENSKY_URL = "https://opensky-network.org/api/states/all"
RESTRICTED_ZONES_PATH = "data/restricted_zones.json"
CACHE_DIR = "data/cache"
AIRPORTS_CACHE = os.path.join(CACHE_DIR, "airports_nearby.json")

# Filtering radius for airports
AIRPORT_RADIUS_KM = 50.0

# OpenSky refresh interval (seconds)
OPENSKY_REFRESH_SECONDS = 300     # 5 minutes
OPENSKY_TIMEOUT = 8.0


class AirspaceService:
    def __init__(self):
        self._airports: List[Dict] = []
        self._airports_loaded = False
        self._airports_origin: Optional[Tuple[float, float]] = None

        self._aircraft: List[Dict] = []
        self._aircraft_last_fetch = 0.0
        self._aircraft_lock = asyncio.Lock()

        self._zones: List[Dict] = []
        self._zones_loaded = False

        os.makedirs(CACHE_DIR, exist_ok=True)

    # ------------------------------------------------------------------
    # Haversine
    # ------------------------------------------------------------------
    @staticmethod
    def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
        R = 6371.0
        p1 = math.radians(lat1)
        p2 = math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lng2 - lng1)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 2 * R * math.asin(math.sqrt(a))

    # ------------------------------------------------------------------
    # Airports
    # ------------------------------------------------------------------
    def _load_airports_from_cache(self) -> bool:
        if not os.path.exists(AIRPORTS_CACHE):
            return False
        try:
            with open(AIRPORTS_CACHE) as f:
                data = json.load(f)
            if data.get("origin") == list(geo_service.get()[:2]):
                self._airports = data.get("airports", [])
                self._airports_loaded = True
                logger.info("Loaded %d airports from cache", len(self._airports))
                return True
        except Exception:
            logger.exception("Airport cache read failed")
        return False

    async def _fetch_airports(self):
        if airgap.enabled:
            airgap.record_block("airspace_service")
            logger.info("air-gap: airports fetch blocked, using cached / empty")
            self._airports = self._airports or []
            self._airports_loaded = True
            return
        lat0, lng0, _ = geo_service.get()
        logger.info("Downloading airports CSV...")

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                r = await client.get(AIRPORTS_URL)
                r.raise_for_status()
                text = r.text
        except Exception as e:
            logger.exception("Airport fetch failed: %s", e)
            return

        airports = []
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            try:
                # Filter to airports with runways (skip heliports and closed fields for now)
                if row.get("type") not in ("large_airport", "medium_airport", "small_airport"):
                    continue
                lat = float(row["latitude_deg"])
                lng = float(row["longitude_deg"])
                d = self._haversine_km(lat0, lng0, lat, lng)
                if d > AIRPORT_RADIUS_KM:
                    continue
                airports.append({
                    "id": row.get("ident", ""),
                    "name": row.get("name", ""),
                    "type": row.get("type", ""),
                    "lat": lat,
                    "lng": lng,
                    "elevation_ft": row.get("elevation_ft", ""),
                    "municipality": row.get("municipality", ""),
                    "distance_km": round(d, 2),
                })
            except (ValueError, KeyError):
                continue

        airports.sort(key=lambda a: a["distance_km"])
        self._airports = airports
        self._airports_loaded = True

        try:
            with open(AIRPORTS_CACHE, "w") as f:
                json.dump({"origin": [lat0, lng0], "airports": airports}, f, indent=2)
        except Exception:
            logger.exception("Airport cache write failed")

        logger.info("Loaded %d airports within %.0f km", len(airports), AIRPORT_RADIUS_KM)

    async def get_airports(self, force: bool = False) -> List[Dict]:
        if not force and self._load_airports_from_cache():
            return self._airports
        if not self._airports_loaded or force:
            await self._fetch_airports()
        return self._airports

    # ------------------------------------------------------------------
    # Live aircraft (OpenSky)
    # ------------------------------------------------------------------
    async def _fetch_aircraft(self):
        if airgap.enabled:
            airgap.record_block("airspace_service")
            self._aircraft = []
            return
        lat0, lng0, _ = geo_service.get()
        # Bounding box ~0.5 degrees around origin (roughly 55 km)
        d = 0.5
        params = {
            "lamin": lat0 - d, "lamax": lat0 + d,
            "lomin": lng0 - d, "lomax": lng0 + d,
        }
        try:
            async with httpx.AsyncClient(timeout=OPENSKY_TIMEOUT) as client:
                r = await client.get(OPENSKY_URL, params=params)
                r.raise_for_status()
                data = r.json()
        except Exception as e:
            logger.warning("OpenSky fetch failed: %s", e)
            return

        states = data.get("states", []) or []
        aircraft = []
        for s in states:
            # OpenSky state vector layout:
            # [icao24, callsign, origin_country, time_position, last_contact,
            #  lng, lat, baro_alt, on_ground, velocity, true_track, ...]
            try:
                icao = s[0]
                callsign = (s[1] or "").strip()
                lng = s[5]
                lat = s[6]
                alt_m = s[7]  # barometric altitude in meters (may be None)
                velocity = s[9]  # m/s
                heading = s[10]  # degrees
                if lat is None or lng is None:
                    continue
                aircraft.append({
                    "icao24": icao,
                    "callsign": callsign or icao,
                    "lat": float(lat),
                    "lng": float(lng),
                    "altitude_m": float(alt_m) if alt_m is not None else None,
                    "velocity_mps": float(velocity) if velocity is not None else None,
                    "heading_deg": float(heading) if heading is not None else None,
                })
            except (IndexError, TypeError, ValueError):
                continue

        self._aircraft = aircraft
        logger.info("OpenSky: %d aircraft in view", len(aircraft))

    async def get_aircraft(self, force: bool = False) -> List[Dict]:
        async with self._aircraft_lock:
            now = time.time()
            if not force and (now - self._aircraft_last_fetch) < OPENSKY_REFRESH_SECONDS:
                return self._aircraft
            await self._fetch_aircraft()
            self._aircraft_last_fetch = now
            return self._aircraft

    # ------------------------------------------------------------------
    # Restricted zones
    # ------------------------------------------------------------------
    def _load_zones(self):
        if not os.path.exists(RESTRICTED_ZONES_PATH):
            self._zones = []
            self._zones_loaded = True
            return
        try:
            with open(RESTRICTED_ZONES_PATH) as f:
                data = json.load(f)
            self._zones = data.get("zones", [])
            self._zones_loaded = True
            logger.info("Loaded %d restricted zones", len(self._zones))
        except Exception:
            logger.exception("Failed to load restricted zones")
            self._zones = []

    def get_zones(self) -> List[Dict]:
        if not self._zones_loaded:
            self._load_zones()
        return self._zones

    # ------------------------------------------------------------------
    # Point-in-polygon (ray casting)
    # ------------------------------------------------------------------
    @staticmethod
    def point_in_polygon(lat: float, lng: float, polygon: List[Dict]) -> bool:
        n = len(polygon)
        if n < 3:
            return False
        inside = False
        j = n - 1
        for i in range(n):
            yi = polygon[i]["lat"]
            xi = polygon[i]["lng"]
            yj = polygon[j]["lat"]
            xj = polygon[j]["lng"]
            if ((yi > lat) != (yj > lat)) and (lng < (xj - xi) * (lat - yi) / (yj - yi + 1e-12) + xi):
                inside = not inside
            j = i
        return inside

    def zone_conflict(self, lat: float, lng: float, alt_m: float) -> Optional[str]:
        """Return the name of the zone the point is inside, or None."""
        for z in self.get_zones():
            max_alt = float(z.get("max_altitude_m", 99999))
            if alt_m > max_alt:
                continue
            if self.point_in_polygon(lat, lng, z.get("polygon", [])):
                return z.get("name", "unnamed")
        return None

    # ------------------------------------------------------------------
    # Snapshot for the frontend / PCS
    # ------------------------------------------------------------------
    async def snapshot(self, force_aircraft: bool = False) -> Dict:
        airports = await self.get_airports()
        aircraft = await self.get_aircraft(force=force_aircraft)
        zones = self.get_zones()
        return {
            "airports": airports,
            "aircraft": aircraft,
            "restricted_zones": zones,
            "aircraft_last_fetch": self._aircraft_last_fetch,
        }


airspace_service = AirspaceService()
