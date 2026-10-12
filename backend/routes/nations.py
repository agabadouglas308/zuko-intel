"""
Nations API — install and inspect nation policy packs.

Endpoints:
  GET  /nations/packs               list all built-in packs
  GET  /nations/packs/{id}          get one pack with full policy content
  POST /nations/packs/{id}/install  install (idempotent)
"""
from fastapi import APIRouter, Depends, HTTPException

from backend.models import User
from backend.routes.auth import get_current_user
from backend.dependencies import require_role
from backend.services.nation_service import nation_service, NationServiceError

router = APIRouter()


@router.get("/nations/packs")
async def list_packs(current_user: User = Depends(get_current_user)):
    return {"packs": nation_service.list_packs()}


@router.get("/nations/packs/{pack_id}")
async def get_pack(pack_id: str, current_user: User = Depends(get_current_user)):
    try:
        p = nation_service.get_pack(pack_id)
    except KeyError as e:
        raise HTTPException(404, str(e))
    return p.to_dict()


@router.post("/nations/packs/{pack_id}/install")
async def install_pack(
    pack_id: str,
    current_user: User = Depends(require_role("admin")),
):
    try:
        result = nation_service.install(pack_id)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(500, f"install failed: {e}")
    return result
