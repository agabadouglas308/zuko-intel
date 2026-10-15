"""
TenantMiddleware — resolves the caller's tenant from the JWT and
attaches a TenantContext to request.state.

Design:
    - Reads the Authorization: Bearer <jwt> header.
    - Decodes the JWT without hitting the DB (secret is local).
    - Builds a TenantContext from the tenant claims.
    - Falls back to default_context() when no token or no tenant claim.
    - Sets request.state.tenant for downstream dependencies.

The middleware is best-effort. It never rejects a request — auth is
enforced separately by the route dependencies. If the JWT is invalid,
the context becomes the default; the route will still 401 if it
requires authentication.
"""
import logging

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from src.tenancy.context import (
    TenantContext,
    context_from_claims,
    default_context,
)

logger = logging.getLogger("middleware.tenant")


class TenantMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        ctx: TenantContext = default_context()

        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
            try:
                from jose import jwt
                from backend.config import settings
                claims = jwt.decode(
                    token,
                    settings.SECRET_KEY,
                    algorithms=[settings.ALGORITHM],
                )
                ctx = context_from_claims(claims)
            except Exception:
                # Auth failures are handled by the route dependency,
                # not here. Keep the default context.
                pass

        request.state.tenant = ctx
        response = await call_next(request)
        return response
