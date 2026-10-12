"""
I18n API — serve locale catalogs to the frontend and expose
translation helpers.

Endpoints:
  GET /i18n/locales                     list available locales
  GET /i18n/locales/{code}              full catalog for a locale
  GET /i18n/resolve                     which locale the server would pick
  POST /i18n/translate                  ad-hoc translation of one key
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.models import User
from backend.routes.auth import get_current_user
from backend.dependencies import get_tenant
from src.i18n import catalog, resolve_locale, FALLBACK_LOCALE
from src.i18n.catalog import CatalogError
from src.tenancy.context import TenantContext

router = APIRouter()


@router.get("/i18n/locales")
async def list_locales(current_user: User = Depends(get_current_user)):
    out = []
    for code in catalog.available_locales():
        try:
            meta = catalog.load(code).get("_meta", {})
        except CatalogError:
            meta = {}
        out.append({
            "code": code,
            "language": meta.get("language", code),
            "direction": meta.get("direction", "ltr"),
            "is_rtl": catalog.is_rtl(code),
        })
    return {"locales": out, "fallback": FALLBACK_LOCALE}


@router.get("/i18n/locales/{code}")
async def get_locale(code: str, current_user: User = Depends(get_current_user)):
    try:
        data = catalog.load(code)
    except CatalogError as e:
        raise HTTPException(404, str(e))
    return {"code": code, "strings": data}


@router.get("/i18n/resolve")
async def resolve(
    requested: Optional[str] = Query(None),
    accept_language: Optional[str] = Query(None),
    tenant: TenantContext = Depends(get_tenant),
    current_user: User = Depends(get_current_user),
):
    # tenant_code "ug" maps to language "en" for now. A future nation
    # pack can declare its default language and we read it here.
    tenant_default = None
    if tenant.tenant_code:
        # Simple heuristic: the nation pack's default_language.
        try:
            from src.nations import load_builtin_pack
            pack = load_builtin_pack(f"{tenant.tenant_code}_default")
            tenant_default = pack.identity.default_language
        except Exception:
            tenant_default = None

    return {
        "resolved": resolve_locale(requested, tenant_default, accept_language),
        "requested": requested,
        "tenant_default": tenant_default,
        "accept_language": accept_language,
    }


class TranslateRequest(BaseModel):
    key: str = Field(..., min_length=1, max_length=200)
    locale: Optional[str] = None
    params: Optional[dict] = None


@router.post("/i18n/translate")
async def translate(
    body: TranslateRequest,
    current_user: User = Depends(get_current_user),
):
    return {
        "key": body.key,
        "locale": body.locale or FALLBACK_LOCALE,
        "text": catalog.translate(
            body.key, body.locale or FALLBACK_LOCALE, **(body.params or {}),
        ),
    }
