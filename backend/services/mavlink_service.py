"""
Manages MAVLink bridges — one per simulated vehicle.
Assigns UDP ports sequentially starting from 14550.
"""

import logging
from typing import Dict, Optional

from src.mavlink.bridge import MAVLinkVehicleBridge
from src.mavlink.conversions import GeoOrigin
from src.simulation.vehicle import VehicleSimulator

logger = logging.getLogger("mavlink.service")


class MAVLinkService:
    BASE_PORT = 14550

    # Default origin (matches the frontend Leaflet base for consistency)
    DEFAULT_LAT = 51.5074
    DEFAULT_LNG = -0.1278
    DEFAULT_ALT_MSL = 0.0

    def __init__(self):
        self.bridges: Dict[str, MAVLinkVehicleBridge] = {}
        self.origin = GeoOrigin(self.DEFAULT_LAT, self.DEFAULT_LNG, self.DEFAULT_ALT_MSL)
        self._next_system_id = 1

    def _next_free_port(self) -> int:
        used = {b.udp_port for b in self.bridges.values()}
        port = self.BASE_PORT
        while port in used:
            port += 1
        return port

    async def attach(self, vehicle: VehicleSimulator) -> MAVLinkVehicleBridge:
        if vehicle.vehicle_id in self.bridges:
            return self.bridges[vehicle.vehicle_id]

        port = self._next_free_port()
        sysid = self._next_system_id
        self._next_system_id += 1

        bridge = MAVLinkVehicleBridge(
            vehicle=vehicle,
            udp_port=port,
            origin=self.origin,
            system_id=sysid,
        )
        await bridge.start()
        self.bridges[vehicle.vehicle_id] = bridge
        logger.info("Attached MAVLink bridge for %s on port %d (sysid=%d)",
                    vehicle.vehicle_id, port, sysid)
        return bridge

    async def detach(self, vehicle_id: str):
        bridge = self.bridges.pop(vehicle_id, None)
        if bridge:
            await bridge.stop()

    def get(self, vehicle_id: str) -> Optional[MAVLinkVehicleBridge]:
        return self.bridges.get(vehicle_id)

    def list_info(self):
        return [b.info() for b in self.bridges.values()]

    async def shutdown(self):
        for vid in list(self.bridges.keys()):
            await self.detach(vid)


# Module-level singleton
mavlink_service = MAVLinkService()
