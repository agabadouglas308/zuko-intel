"""
Coordinate conversions between the local NED frame used by the simulator
and WGS-84 lat/lng used by MAVLink.
"""

import math

METERS_PER_DEG_LAT = 111320.0


class GeoOrigin:
    """
    A fixed geographic origin. The simulator's (0, 0, 0) maps to this point.
    """

    def __init__(self, lat: float, lng: float, alt_msl: float = 0.0):
        self.lat = lat
        self.lng = lng
        self.alt_msl = alt_msl

    def local_to_global(self, north_m: float, east_m: float, alt_agl_m: float):
        """
        Convert local NED-style offsets (north, east, up) to lat/lng/alt.
        Returns (lat, lng, alt_msl).
        """
        lat = self.lat + north_m / METERS_PER_DEG_LAT
        lng = self.lng + east_m / (METERS_PER_DEG_LAT * math.cos(math.radians(self.lat)))
        alt = self.alt_msl + alt_agl_m
        return lat, lng, alt

    def global_to_local(self, lat: float, lng: float, alt_msl: float):
        """
        Inverse: lat/lng/alt to local (north, east, up).
        """
        north = (lat - self.lat) * METERS_PER_DEG_LAT
        east = (lng - self.lng) * METERS_PER_DEG_LAT * math.cos(math.radians(self.lat))
        up = alt_msl - self.alt_msl
        return north, east, up
