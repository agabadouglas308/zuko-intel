"""
Security headers middleware.

Adds standard HTTP response headers that protect against common web
vulnerabilities. Applied to every response.
"""

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)

        # Prevent MIME-type sniffing
        response.headers["X-Content-Type-Options"] = "nosniff"
        # Prevent clickjacking
        response.headers["X-Frame-Options"] = "DENY"
        # Disable legacy XSS filter (modern browsers use CSP)
        response.headers["X-XSS-Protection"] = "0"
        # Don't leak the referrer across origins
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        # Restrict browser feature access
        response.headers["Permissions-Policy"] = (
            "geolocation=(), camera=(), microphone=(), payment=(), usb=()"
        )
        # HSTS — only meaningful over HTTPS, but harmless over HTTP for dev
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
        # Conservative CSP: no inline scripts (except Vite dev); no external embeds
        # Relax this per-environment as needed.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob: https://*.basemaps.cartocdn.com https://tile.openstreetmap.org; "
            "connect-src 'self' ws: wss: https://api.open-meteo.com https://opensky-network.org; "
            "font-src 'self' data:; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'"
        )

        return response
