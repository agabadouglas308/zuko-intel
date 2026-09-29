from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import Optional

from backend.database import get_db
from backend.models import User
from backend.routes.auth import get_current_user
from src.agent.agent import Agent

router = APIRouter()

class AskRequest(BaseModel):
    prompt: str
    wait_for_approval: bool = True

@router.post("/agent/ask")
async def ask_agent(
    request: AskRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    agent = Agent(db=db, current_user=current_user)
    result = agent.ask(request.prompt, user_role=current_user.role, wait_for_approval=request.wait_for_approval)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result

class DiscoverRequest(BaseModel):
    name: str
    description: str
    language: str = "python"
    parameters_schema: dict = {}
    code_template: str = ""

@router.post("/tool/discover")
async def discover_tool(
    request: DiscoverRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    # Optionally restrict to admin/approver roles
    if current_user.role not in ["admin", "approver"]:
        raise HTTPException(status_code=403, detail="Only admin or approver can discover tools")
    agent = Agent(db=db, current_user=current_user)
    result = agent.discover_tool(
        name=request.name,
        description=request.description,
        language=request.language,
        parameters_schema=request.parameters_schema,
        code_template=request.code_template
    )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result

@router.get("/tools")
async def list_tools(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    agent = Agent(db=db, current_user=current_user)
    return agent.list_tools()

@router.delete("/tool/{name}")
async def delete_tool(
    name: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.role not in ["admin", "approver"]:
        raise HTTPException(status_code=403, detail="Only admin or approver can delete tools")
    agent = Agent(db=db, current_user=current_user)
    result = agent.delete_tool(name)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result
