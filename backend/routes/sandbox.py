from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import Dict, Any, Optional

from backend.database import get_db
from backend.models import User
from backend.routes.auth import get_current_user
from backend.services.sandbox_service import SandboxService
from backend.config import settings

router = APIRouter()


class SandboxExecuteRequest(BaseModel):
    tool_name: str
    parameters: Dict[str, Any] = {}
    code: str
    language: str = "python"


class SandboxExecuteResponse(BaseModel):
    status: str
    execution_id: Optional[str] = None
    stdout: Optional[str] = None
    stderr: Optional[str] = None
    exit_code: Optional[int] = None


@router.post("/sandbox/execute", response_model=SandboxExecuteResponse)
async def execute_sandbox(
    request: SandboxExecuteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not settings.SANDBOX_ENABLED:
        raise HTTPException(status_code=503, detail="Sandbox execution is disabled")
    service = SandboxService(db, current_user)
    result = service.execute_tool(
        tool_name=request.tool_name,
        parameters=request.parameters,
        code=request.code,
        language=request.language,
    )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return SandboxExecuteResponse(**result)
