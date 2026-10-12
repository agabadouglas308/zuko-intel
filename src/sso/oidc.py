"""
OIDC service — the four steps of the authorization code flow.

    discover(issuer)          fetch .well-known/openid-configuration
    build_authorize_url(...)  construct the redirect to the IdP
    exchange_code(...)        POST the code, receive tokens
    verify_id_token(...)      verify the ID token's signature + claims

Each step is a method so tests can monkeypatch one without touching
the others. No state is stored on the instance between calls.
"""
import logging
import time
from typing import Any, Dict, Optional, Tuple

import httpx

logger = logging.getLogger("sso.oidc")


class OIDCError(Exception):
    pass


class OIDCService:
    DISCOVERY_TIMEOUT = 10.0
    TOKEN_TIMEOUT = 15.0

    def __init__(self):
        # issuer -> (discovery_doc, fetched_at)
        self._discovery_cache: Dict[str, Tuple[Dict[str, Any], float]] = {}
        self._discovery_ttl_s = 3600.0

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------
    async def discover(self, issuer: str) -> Dict[str, Any]:
        """
        Fetch and cache the OpenID configuration document.
        Cached for 1 hour per issuer.
        """
        now = time.time()
        cached = self._discovery_cache.get(issuer)
        if cached and (now - cached[1]) < self._discovery_ttl_s:
            return cached[0]

        url = issuer.rstrip("/") + "/.well-known/openid-configuration"
        try:
            async with httpx.AsyncClient(timeout=self.DISCOVERY_TIMEOUT) as c:
                r = await c.get(url)
                r.raise_for_status()
                doc = r.json()
        except Exception as e:
            raise OIDCError(f"discovery failed for {issuer}: {e}") from e

        for required in ("authorization_endpoint", "token_endpoint", "jwks_uri", "issuer"):
            if required not in doc:
                raise OIDCError(f"discovery doc missing '{required}'")

        self._discovery_cache[issuer] = (doc, now)
        return doc

    # ------------------------------------------------------------------
    # Authorize URL
    # ------------------------------------------------------------------
    def build_authorize_url(
        self,
        doc: Dict[str, Any],
        client_id: str,
        redirect_uri: str,
        state: str,
        nonce: str,
        scope: str = "openid email profile",
    ) -> str:
        """Construct the redirect to the IdP's authorization endpoint."""
        from urllib.parse import urlencode
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": scope,
            "state": state,
            "nonce": nonce,
        }
        base = doc["authorization_endpoint"]
        sep = "&" if "?" in base else "?"
        return f"{base}{sep}{urlencode(params)}"

    # ------------------------------------------------------------------
    # Token exchange
    # ------------------------------------------------------------------
    async def exchange_code(
        self,
        doc: Dict[str, Any],
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        code: str,
    ) -> Dict[str, Any]:
        """Exchange the authorization code for tokens."""
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "client_secret": client_secret,
        }
        try:
            async with httpx.AsyncClient(timeout=self.TOKEN_TIMEOUT) as c:
                r = await c.post(doc["token_endpoint"], data=data)
                if r.status_code != 200:
                    raise OIDCError(
                        f"token endpoint returned {r.status_code}: {r.text[:200]}"
                    )
                return r.json()
        except OIDCError:
            raise
        except Exception as e:
            raise OIDCError(f"token exchange failed: {e}") from e

    # ------------------------------------------------------------------
    # ID token verification
    # ------------------------------------------------------------------
    async def verify_id_token(
        self,
        doc: Dict[str, Any],
        id_token: str,
        audience: str,
        nonce: Optional[str] = None,
        issuer: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Verify signature (via JWKS) + standard claims, then return the
        decoded claims. Raises OIDCError on any failure.
        """
        try:
            from jose import jwt
            from jose.exceptions import JWTError
        except ImportError as e:
            raise OIDCError("python-jose is required for ID token verification") from e

        # Fetch JWKS
        try:
            async with httpx.AsyncClient(timeout=self.DISCOVERY_TIMEOUT) as c:
                r = await c.get(doc["jwks_uri"])
                r.raise_for_status()
                jwks = r.json()
        except Exception as e:
            raise OIDCError(f"JWKS fetch failed: {e}") from e

        # Build the key set from the JWKS 'keys' array.
        try:
            keys = jwks.get("keys", [])
            if not keys:
                raise OIDCError("JWKS contains no keys")
        except Exception as e:
            raise OIDCError(f"invalid JWKS: {e}") from e

        # Try each key until one verifies. jose can build a key from
        # the JWK dict directly.
        last_error: Optional[Exception] = None
        for k in keys:
            try:
                claims = jwt.decode(
                    id_token,
                    k,
                    algorithms=doc.get("id_token_signing_alg_values_supported", ["RS256"]),
                    audience=audience,
                    issuer=issuer or doc["issuer"],
                    options={"verify_at_hash": False},
                )
                # Nonce check (if provided)
                if nonce and claims.get("nonce") != nonce:
                    raise OIDCError("nonce mismatch")
                return claims
            except JWTError as e:
                last_error = e
                continue
            except OIDCError:
                raise
            except Exception as e:
                last_error = e
                continue

        raise OIDCError(f"ID token verification failed: {last_error}")


oidc_service = OIDCService()
