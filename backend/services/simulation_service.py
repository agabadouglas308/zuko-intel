"""
Simulation manager — now with PostgreSQL persistence.

- Vehicles are written to the DB every 2 seconds (non-blocking via thread pool)
- On backend startup, vehicles are rehydrated from the DB
- On delete, the row is removed
"""

import asyncio
import logging
import time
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
        self._persist_interval = 2.0

    # ------------------------------------------------------------------
    # In-memory CRUD
    # ------------------------------------------------------------------
    def create_vehicle(self, vehicle_id: str, home: tuple = (0.0, 0.0, 0.0),
                       name: Optional[str] = None) -> VehicleSimulator:
        v = VehicleSimulator(vehicle_id, home=home, name=name)
        self.vehicles[vehicle_id] = v
        logger.info("Vehicle created in memory: %s (%s)", vehicle_id, v.name)

        # Persist immediately so it survives an immediate restart
        try:
            self._persist_vehicle(v)
        except Exception:
            logger.exception("Immediate persist failed for %s", vehicle_id)

        return v

    def get_vehicle(self, vehicle_id: str) -> Optional[VehicleSimulator]:
        return self.vehicles.get(vehicle_id)

    def list_vehicles(self) -> List[str]:
        return list(self.vehicles.keys())

    def remove_vehicle(self, vehicle_id: str) -> bool:
        if vehicle_id in self.vehicles:
            del self.vehicles[vehicle_id]
            try:
                self._delete_vehicle_row(vehicle_id)
            except Exception:
                logger.exception("DB delete failed for %s", vehicle_id)
            return True
        return False

    # ------------------------------------------------------------------
    # DB persistence helpers
    # ------------------------------------------------------------------
    def _persist_vehicle(self, v: VehicleSimulator):
        from backend.database import SessionLocal
        from backend.models import Vehicle as VehicleModel

        db = SessionLocal()
        try:
            data = v.to_db_dict()
            existing = db.query(VehicleModel).filter(VehicleModel.id == v.vehicle_id).first()
            if existing:
                for k, val in data.items():
                    if k != "id":
                        setattr(existing, k, val)
            else:
                db.add(VehicleModel(**data))
            db.commit()
        finally:
            db.close()

    def _delete_vehicle_row(self, vehicle_id: str):
        from backend.database import SessionLocal
        from backend.models import Vehicle as VehicleModel

        db = SessionLocal()
        try:
            db.query(VehicleModel).filter(VehicleModel.id == vehicle_id).delete()
            db.commit()
        finally:
            db.close()

    def _persist_all(self):
        """Sync method — called from a thread pool by the tick loop."""
        for v in list(self.vehicles.values()):
            self._persist_vehicle(v)

    def load_from_db(self) -> int:
        """Load all persisted vehicles into memory. Called on startup."""
        from backend.database import SessionLocal
        from backend.models import Vehicle as VehicleModel

        db = SessionLocal()
        count = 0
        try:
            rows = db.query(VehicleModel).all()
            for row in rows:
                try:
                    data = {
                        "id": row.id,
                        "name": row.name,
                        "status": row.status,
                        "home_x": row.home_x, "home_y": row.home_y, "home_z": row.home_z,
                        "pos_x": row.pos_x, "pos_y": row.pos_y, "pos_z": row.pos_z,
                        "vel_x": row.vel_x, "vel_y": row.vel_y, "vel_z": row.vel_z,
                        "heading": row.heading,
                        "battery": row.battery,
                        "gps_ok": row.gps_ok,
                        "motor_ok": row.motor_ok,
                        "target_x": row.target_x,
                        "target_y": row.target_y,
                        "target_z": row.target_z,
                        "capabilities": row.capabilities,
                    }
                    v = VehicleSimulator.from_db_dict(data)
                    # If the vehicle was mid-flight when we shut down,
                    # leave it where it was but mark it as paused so it doesn't
                    # silently resume without operator confirmation.
                    if v.status in ("takeoff", "flying", "landing"):
                        logger.warning(
                            "Vehicle %s was in '%s' state at shutdown — marking as 'paused'",
                            v.vehicle_id, v.status,
                        )
                        v.status = "paused"
                        v.target = None
                    self.vehicles[v.vehicle_id] = v
                    count += 1
                except Exception:
                    logger.exception("Failed to rehydrate vehicle %s", row.id)
            logger.info("Rehydrated %d vehicles from DB", count)
        finally:
            db.close()
        return count

    # ------------------------------------------------------------------
    # Tick loop
    # ------------------------------------------------------------------
    async def start_loop(self, tick_interval: float = 0.1):
        self._running = True
        logger.info("Simulation tick loop started (interval=%.2fs)", tick_interval)

        weather = None
        last_weather_fetch = 0.0
        last_persist = 0.0

        while self._running:
            now = time.time()

            # Weather refresh (cached 10 min inside the service; we check every 60s)
            if now - last_weather_fetch > 60:
                try:
                    weather = await weather_service.get()
                    last_weather_fetch = now
                except Exception:
                    logger.exception("Weather refresh failed")

            if weather is not None:
                for v in list(self.vehicles.values()):
                    v.weather = weather

            # Advance physics
            for v in list(self.vehicles.values()):
                dt = now - v.last_tick
                if dt > 0:
                    v.tick(dt)

            # Persist state every N seconds (non-blocking)
            if now - last_persist > self._persist_interval:
                last_persist = now
                try:
                    await asyncio.to_thread(self._persist_all)
                except Exception:
                    logger.exception("Periodic persistence failed")

            await asyncio.sleep(tick_interval)

    def stop(self):
        self._running = False
        logger.info("Simulation tick loop stopped")

        # Final persist on shutdown
        try:
            self._persist_all()
            logger.info("Final vehicle state persisted")
        except Exception:
            logger.exception("Final persist failed")


# Module-level singleton
simulation_manager = SimulationManager()
