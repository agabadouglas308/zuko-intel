"""
Sun position and daylight state for the sim origin.

Uses the `astral` library — no external calls, works offline.
Cached for 5 minutes.
"""

import logging
import time
from datetime import datetime, timezone
from typing import Dict

from astral import Observer
from astral.sun import sun, elevation

from backend.services.geo_service import geo_service

logger = logging.getLogger("solar.service")


class SolarService:
    REFRESH_SECONDS = 300

    def __init__(self):
        self._state: Dict = {}
        self._last_fetch: float = 0.0

    def _compute(self) -> Dict:
        lat, lng, _ = geo_service.get()
        observer = Observer(latitude=lat, longitude=lng)

        now = datetime.now(timezone.utc)
        today = now.date()

        try:
            s = sun(observer, date=today, tzinfo=timezone.utc)
            sunrise = s["sunrise"]
            sunset = s["sunset"]
            noon = s["noon"]
        except Exception as e:
            logger.warning("astral sun() failed: %s", e)
            return {
                "is_daylight": True,
                "sun_elevation_deg": 0.0,
                "sunrise": None,
                "sunset": None,
                "solar_noon": None,
                "day_length_hours": None,
                "source": "fallback",
                "computed_at": time.time(),
            }

        elev_deg = elevation(observer, now, with_refraction=True)
        # Daylight = sun above horizon (with refraction, -0.833° is standard)
        daylight = elev_deg > -0.833

        day_len = (sunset - sunrise).total_seconds() / 3600.0

        # Simple cloud-free irradiance estimate: peak ~1000 W/m² at solar noon.
        # Scale by sin(elevation) clamped to [0, 1].
        import math
        irr = 0.0
        if daylight and elev_deg > 0:
            irr = 1000.0 * math.sin(math.radians(min(elev_deg, 90.0)))

        return {
            "is_daylight": daylight,
            "sun_elevation_deg": round(elev_deg, 2),
            "sunrise": sunrise.isoformat(),
            "sunset": sunset.isoformat(),
            "solar_noon": noon.isoformat(),
            "day_length_hours": round(day_len, 2),
            "irradiance_wm2": round(irr, 1),
            "source": "astral",
            "computed_at": time.time(),
        }

    def get(self, force: bool = False) -> Dict:
        now = time.time()
        if not force and self._state and (now - self._last_fetch) < self.REFRESH_SECONDS:
            return self._state
        self._state = self._compute()
        self._last_fetch = now
        return self._state


solar_service = SolarService()
