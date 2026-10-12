"""
Live weather from Open-Meteo (free, no key required).

Caches the current conditions for the sim origin and exposes them:
  temperature_c, wind_speed_mps, wind_direction_deg,
  wind_north_mps, wind_east_mps, humidity_pct, visibility_m

Refresh interval: 10 minutes.
"""

import asyncio
import logging
import math
import time
from typing import Dict, Optional

import httpx

from backend.services.geo_service import geo_service
from src.system.airgap import airgap

logger = logging.getLogger("weather.service")


class WeatherService:
    REFRESH_SECONDS = 600          # 10 minutes
    TIMEOUT_SECONDS = 5.0

    def __init__(self):
        self._weather: Optional[Dict] = None
        self._last_fetch: float = 0.0
        self._lock = asyncio.Lock()

    def _wind_components(self, speed_mps: float, direction_deg: float):
        """
        Convert wind speed+direction (from) to north/east components of the
        wind velocity vector (blowing toward).
        """
        rad = math.radians(direction_deg)
        # Blowing FROM direction → vector points TOWARD (dir + 180)
        wind_east = -speed_mps * math.sin(rad)
        wind_north = -speed_mps * math.cos(rad)
        return wind_north, wind_east

    async def _fetch(self) -> Dict:
        if airgap.enabled:
            airgap.record_block("weather_service")
            logger.info("air-gap: weather fetch blocked, returning fallback")
            return self._fallback()
        lat, lng, _ = geo_service.get()
        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat}&longitude={lng}"
            "&current=temperature_2m,relative_humidity_2m,"
            "wind_speed_10m,wind_direction_10m,visibility"
            "&wind_speed_unit=ms"
        )
        async with httpx.AsyncClient(timeout=self.TIMEOUT_SECONDS) as client:
            r = await client.get(url)
            r.raise_for_status()
            data = r.json()

        cur = data.get("current", {})
        temp = float(cur.get("temperature_2m", 20.0))
        speed = float(cur.get("wind_speed_10m", 0.0))
        direction = float(cur.get("wind_direction_10m", 0.0))
        humidity = float(cur.get("relative_humidity_2m", 50.0))
        visibility = float(cur.get("visibility", 10000.0))

        n, e = self._wind_components(speed, direction)

        weather = {
            "temperature_c": temp,
            "humidity_pct": humidity,
            "wind_speed_mps": speed,
            "wind_direction_deg": direction,
            "wind_north_mps": n,
            "wind_east_mps": e,
            "visibility_m": visibility,
            "source": "open-meteo",
            "fetched_at": time.time(),
        }
        logger.info(
            "Weather updated: temp=%.1fC wind=%.1fm/s@%.0f° vis=%.0fm",
            temp, speed, direction, visibility,
        )
        return weather

    def _fallback(self) -> Dict:
        return {
            "temperature_c": 20.0,
            "humidity_pct": 50.0,
            "wind_speed_mps": 0.0,
            "wind_direction_deg": 0.0,
            "wind_north_mps": 0.0,
            "wind_east_mps": 0.0,
            "visibility_m": 10000.0,
            "source": "airgap_fallback",
            "fetched_at": time.time(),
        }

    async def get(self, force_refresh: bool = False) -> Dict:
        if airgap.enabled and not self._weather:
            # Prime with a fallback so the caller always gets a dict.
            async with self._lock:
                if not self._weather:
                    self._weather = self._fallback()
                    self._last_fetch = time.time()
            return self._weather
        async with self._lock:
            now = time.time()
            if not force_refresh and self._weather and (now - self._last_fetch) < self.REFRESH_SECONDS:
                return self._weather
            try:
                self._weather = await self._fetch()
                self._last_fetch = now
            except Exception as e:
                # Compact warning — no traceback spam when offline
                logger.warning(
                    "Weather fetch failed (%s: %s) — using cached/fallback",
                    type(e).__name__, str(e)[:120],
                )
                if not self._weather:
                    # Fallback: benign weather
                    self._weather = {
                        "temperature_c": 20.0,
                        "humidity_pct": 50.0,
                        "wind_speed_mps": 0.0,
                        "wind_direction_deg": 0.0,
                        "wind_north_mps": 0.0,
                        "wind_east_mps": 0.0,
                        "visibility_m": 10000.0,
                        "source": "fallback",
                        "fetched_at": now,
                    }
            return self._weather

    def get_cached(self) -> Optional[Dict]:
        return self._weather


weather_service = WeatherService()
