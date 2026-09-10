from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime

class WaypointSchema(BaseModel):
    x: float
    y: float
    z: float
    tolerance: float = 2.0

class MissionCreate(BaseModel):
    name: str
    waypoints: List[WaypointSchema]
    battery_capacity: float = 100.0
    max_altitude: float = 120.0

class MissionResponse(BaseModel):
    id: str
    name: str
    waypoints: List[WaypointSchema]
    battery_capacity: float
    max_altitude: float
    status: str
    created_at: datetime
    updated_at: Optional[datetime]
    completed_at: Optional[datetime]
    error_message: Optional[str]

class ValidationResponse(BaseModel):
    mission_id: str
    is_valid: bool
    violations: List[str]
    battery_margin: Optional[float]
    status: str

class HealthResponse(BaseModel):
    status: str
    version: str
    database: str
