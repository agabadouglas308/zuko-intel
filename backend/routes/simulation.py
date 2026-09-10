import asyncio
import uuid
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from typing import Dict, Any, List

from backend.services.simulation_service import simulation_manager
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


@router.post("/sim/vehicles")
async def create_vehicle(
    req: CreateVehicleRequest,
    current_user: User = Depends(get_current_user),
):
    vehicle_id = str(uuid.uuid4())[:8]
    v = simulation_manager.create_vehicle(
        vehicle_id, home=(req.home_x, req.home_y, req.home_z)
    )
    return {
        "vehicle_id": vehicle_id,
        "name": req.name,
        "status": v.status,
        "created_by": current_user.username,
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
    return v.telemetry()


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
    result = v.set_failure(req.mode, req.enable)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Failure injection failed"))
    return result


@router.delete("/sim/vehicles/{vehicle_id}")
async def delete_vehicle(
    vehicle_id: str, current_user: User = Depends(get_current_user)
):
    if simulation_manager.remove_vehicle(vehicle_id):
        return {"ok": True}
    raise HTTPException(status_code=404, detail="Vehicle not found")


@router.websocket("/sim/vehicles/{vehicle_id}/ws")
async def websocket_telemetry(websocket: WebSocket, vehicle_id: str):
    """WebSocket stream of telemetry at ~2 Hz."""
    await websocket.accept()
    try:
        while True:
            v = simulation_manager.get_vehicle(vehicle_id)
            if not v:
                await websocket.send_json({"error": "Vehicle not found"})
                break
            await websocket.send_json(v.telemetry())
            await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        pass
    except Exception:
        try:
            await websocket.close()
        except Exception:
            pass
