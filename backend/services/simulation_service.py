import asyncio
import time
import logging
from typing import Dict, List, Optional

from src.simulation.vehicle import VehicleSimulator
from backend.services.weather_service import weather_service

logger = logging.getLogger("simulation.service")


class SimulationManager:
    """Singleton manager for all simulated vehicles."""

    def __init__(self):
        self.vehicles: Dict[str, VehicleSimulator] = {}
        self._running = False
        self._task: Optional[asyncio.Task] = None

    def create_vehicle(self, vehicle_id: str, home: tuple = (0.0, 0.0, 0.0)) -> VehicleSimulator:
        v = VehicleSimulator(vehicle_id, home=home)
        self.vehicles[vehicle_id] = v
        logger.info("Vehicle created: %s", vehicle_id)
        return v

    def get_vehicle(self, vehicle_id: str) -> Optional[VehicleSimulator]:
        return self.vehicles.get(vehicle_id)

    def list_vehicles(self) -> List[str]:
        return list(self.vehicles.keys())

    def remove_vehicle(self, vehicle_id: str) -> bool:
        if vehicle_id in self.vehicles:
            del self.vehicles[vehicle_id]
            return True
        return False

    async def start_loop(self, tick_interval: float = 0.1):
        """Background tick loop. Advances every vehicle by dt seconds."""
        self._running = True
        logger.info("Simulation tick loop started (interval=%.2fs)", tick_interval)
        weather = None
        last_weather_fetch = 0.0

        while self._running:
            now = time.time()

            # Refresh weather at most once every 60 seconds; WeatherService caches for 10 min
            if now - last_weather_fetch > 60:
                try:
                    weather = await weather_service.get()
                    last_weather_fetch = now
                except Exception:
                    logger.exception("Weather refresh failed")

            if weather is not None:
                for v in list(self.vehicles.values()):
                    v.weather = weather

            for v in list(self.vehicles.values()):
                dt = now - v.last_tick
                if dt > 0:
                    v.tick(dt)
            await asyncio.sleep(tick_interval)

    def stop(self):
        self._running = False
        logger.info("Simulation tick loop stopped")


# Module-level singleton
simulation_manager = SimulationManager()
