import asyncio
import uuid
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, Query
from pydantic import BaseModel
from typing import Dict, Any, List

from backend.services.simulation_service import simulation_manager
from backend.services.mavlink_service import mavlink_service
from backend.services.geo_service import geo_service
from backend.services.weather_service import weather_service
from backend.services.airspace_service import airspace_service
from backend.services.solar_service import solar_service
from backend.routes.auth import get_current_user
from backend.models import User

router = APIRouter()


class CreateVehicleRequest(BaseModel):
    name: str
    home_x: float = 0.0
    home_y: float = 0.0
    home_z: float = 0.0


class CommandRequest(BaseModel):
    command: str
    parameters: Dict[str, Any] = {}


class FailureRequest(BaseModel):
    mode: str
    enable: bool = True



def _enrich_telemetry(t: dict, estimated: dict = None) -> dict:
    """
    Augment a telemetry payload with:
      - true_position: the simulator's ground truth
      - position: the estimated (sensor-fused) position
      - global: lat/lng/alt_msl derived from the estimated position
      - sensor_health: individual sensor status
    """
    # Preserve the true position under an explicit key
    t["true_position"] = dict(t.get("position", {}))

    # Replace position with the estimated one (what a real system would report)
    if estimated is not None:
        t["position"] = estimated.get("position", t["position"])
        t["heading_estimated"] = estimated.get("heading", t.get("heading"))
        t["sensor_health"] = estimated.get("sensor_health", {})

    # Global coords from the estimated (reported) position
    pos = t.get("position", {})
    g = geo_service.local_to_global(
        north_m=pos.get("y", 0.0),
        east_m=pos.get("x", 0.0),
        up_m=pos.get("z", 0.0),
    )
    t["global"] = g

    # Compute the estimation error (true - estimated)
    tp = t["true_position"]
    ep = t["position"]
    t["estimation_error_m"] = round(
        ((tp.get("x", 0) - ep.get("x", 0)) ** 2 +
         (tp.get("y", 0) - ep.get("y", 0)) ** 2 +
         (tp.get("z", 0) - ep.get("z", 0)) ** 2) ** 0.5,
        3,
    )
    return t


@router.post("/sim/vehicles")
async def create_vehicle(
    req: CreateVehicleRequest,
    current_user: User = Depends(get_current_user),
):
    vehicle_id = str(uuid.uuid4())[:8]
    v = simulation_manager.create_vehicle(
        vehicle_id, home=(req.home_x, req.home_y, req.home_z), name=req.name
    )
    # Attach a MAVLink bridge on the next free UDP port
    bridge = await mavlink_service.attach(v)
    return {
        "vehicle_id": vehicle_id,
        "name": req.name,
        "status": v.status,
        "created_by": current_user.username,
        "mavlink": bridge.info(),
    }


@router.get("/sim/vehicles")
async def list_vehicles(current_user: User = Depends(get_current_user)):
    return {"vehicles": simulation_manager.list_vehicles()}


@router.get("/sim/vehicles/{vehicle_id}/telemetry")
async def get_telemetry(
    vehicle_id: str, current_user: User = Depends(get_current_user)
):
    v = simulation_manager.get_vehicle(vehicle_id)
    if not v:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    return _enrich_telemetry(v.telemetry(), estimated=v.estimated_state())


@router.get("/sim/vehicles/{vehicle_id}/telemetry/history")
async def get_telemetry_history(
    vehicle_id: str,
    since: float = Query(..., description="Unix timestamp (seconds). Returns snapshots strictly after this."),
    current_user: User = Depends(get_current_user),
):
    """
    Return all telemetry snapshots recorded by the vehicle after the
    given timestamp. Used by the ground station to reconcile after a
    link outage: it asks "what did you look like while I couldn't
    reach you?"

    Snapshots are recorded at ~2 Hz during simulation ticks. The
    buffer is bounded (default 3000 entries, ~25 min of flight).
    """
    v = simulation_manager.get_vehicle(vehicle_id)
    if not v:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    snapshots = v.telemetry_history_since(float(since))
    return {
        "vehicle_id": vehicle_id,
        "since": since,
        "count": len(snapshots),
        "items": snapshots,
    }


@router.post("/sim/vehicles/{vehicle_id}/command")
async def send_command(
    vehicle_id: str,
    req: CommandRequest,
    current_user: User = Depends(get_current_user),
):
    v = simulation_manager.get_vehicle(vehicle_id)
    if not v:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    result = v.command(req.command, req.parameters)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Command failed"))
    return result


@router.post("/sim/vehicles/{vehicle_id}/failure")
async def inject_failure(
    vehicle_id: str,
    req: FailureRequest,
    current_user: User = Depends(get_current_user),
):
    v = simulation_manager.get_vehicle(vehicle_id)
    if not v:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    # Sensor-specific failure modes go to the SensorSuite
    sensor_modes = {"gps_loss", "baro_loss", "compass_loss", "baro_drift", "compass_error"}
    # battery_drop is handled by the simulator core, not the sensor suite
    vehicle_modes = {"motor_failure", "battery_drop"}
    if req.mode in sensor_modes:
        result = v.set_sensor_failure(req.mode, req.enable)
    else:
        result = v.set_failure(req.mode, req.enable)

    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Failure injection failed"))
    return result


@router.get("/sim/vehicles/{vehicle_id}/sensors")
async def get_sensor_readings(
    vehicle_id: str,
    current_user: User = Depends(get_current_user),
):
    v = simulation_manager.get_vehicle(vehicle_id)
    if not v:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    return {
        "vehicle_id": vehicle_id,
        "readings": v.sensor_readings(),
        "estimated": v.estimated_state(),
        "true_position": {
            "x": v.position[0],
            "y": v.position[1],
            "z": v.position[2],
        },
    }


@router.delete("/sim/vehicles/{vehicle_id}")
async def delete_vehicle(
    vehicle_id: str, current_user: User = Depends(get_current_user)
):
    await mavlink_service.detach(vehicle_id)
    if simulation_manager.remove_vehicle(vehicle_id):
        return {"ok": True}
    raise HTTPException(status_code=404, detail="Vehicle not found")


@router.get("/sim/vehicles/{vehicle_id}/mavlink")
async def get_mavlink_info(
    vehicle_id: str, current_user: User = Depends(get_current_user)
):
    info = mavlink_service.get(vehicle_id)
    if not info:
        raise HTTPException(status_code=404, detail="No MAVLink bridge for this vehicle")
    return info.info()


@router.get("/sim/mavlink")
async def list_all_mavlink(current_user: User = Depends(get_current_user)):
    return {"bridges": mavlink_service.list_info()}


@router.websocket("/sim/vehicles/{vehicle_id}/ws")
async def websocket_telemetry(websocket: WebSocket, vehicle_id: str, ticket: str = Query(...)):
    """WebSocket stream of telemetry at ~2 Hz."""
    # Ticket-based auth
    from backend.services.ws_ticket_service import ws_ticket_service
    # We accept the connection only if a valid ticket is consumed.
    if not ws_ticket_service.consume(ticket):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        while True:
            v = simulation_manager.get_vehicle(vehicle_id)
            if not v:
                await websocket.send_json({"error": "Vehicle not found"})
                break
            await websocket.send_json(_enrich_telemetry(v.telemetry(), estimated=v.estimated_state()))
            await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        pass
    except Exception:
        try:
            await websocket.close()
        except Exception:
            pass

class OriginUpdate(BaseModel):
    lat: float
    lng: float
    alt_msl: float = 0.0


@router.get("/sim/origin")
async def get_origin(current_user: User = Depends(get_current_user)):
    return geo_service.info()


@router.post("/sim/origin")
async def set_origin(
    req: OriginUpdate,
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in ("admin", "approver"):
        raise HTTPException(status_code=403, detail="Only admin/approver can change origin")
    geo_service.set(req.lat, req.lng, req.alt_msl)
    return {"ok": True, "origin": geo_service.info()}


@router.get("/sim/config")
async def get_sim_config(current_user: User = Depends(get_current_user)):
    """Public config the frontend needs (origin, etc)."""
    return {
        "origin": geo_service.info(),
    }

@router.get("/sim/weather")
async def get_weather(
    refresh: bool = False,
    current_user: User = Depends(get_current_user),
):
    """Return current weather at the sim origin. Use ?refresh=true to force a re-fetch."""
    w = await weather_service.get(force_refresh=refresh)
    return w

@router.get("/sim/airspace")
async def get_airspace(
    refresh: bool = False,
    current_user: User = Depends(get_current_user),
):
    """Return airports, live aircraft, and restricted zones near the origin."""
    return await airspace_service.snapshot(force_aircraft=refresh)

@router.get("/sim/solar")
async def get_solar(
    refresh: bool = False,
    current_user: User = Depends(get_current_user),
):
    """Return current sun state at the sim origin."""
    return solar_service.get(force=refresh)
