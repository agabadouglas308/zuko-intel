#!/usr/bin/env python3
"""
Stub OIDC Identity Provider.

For demo and integration testing only. It implements just enough of the
OpenID Connect authorization code flow for ZukoIntel to complete a
login end-to-end:

    GET  /.well-known/openid-configuration   discovery
    GET  /authorize                          fake login page -> redirect
    POST /token                              code -> access + id token
    GET  /jwks                               public key set

The stub auto-approves every authorization request after a one-second
delay (giving the demo a realistic "please wait" feel), signs a
configurable ID token, and redirects back to ZukoIntel.

Run:
    python scripts/stub_idp.py --port 9999

Then create a ZukoIntel SSO config pointing at:
    issuer:      http://localhost:9999
    redirect_uri http://localhost:8001/auth/sso/callback
"""
import argparse
import base64
import json
import secrets
import time
import uuid
from typing import Any, Dict, Optional
from urllib.parse import urlencode

from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from jose import jwt
from jose.utils import long_to_base64

# ---------------------------------------------------------------------------
# RSA keypair for signing — generated fresh on each server start.
# ---------------------------------------------------------------------------

from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization

_priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_pub = _priv.public_key()

_priv_pem = _priv.private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.PKCS8,
    encryption_algorithm=serialization.NoEncryption(),
)

def _b64u(n: int) -> str:
    data = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

_pub_numbers = _pub.public_numbers()
KID = "stub-idp-key-1"
JWKS = {
    "keys": [
        {
            "kty": "RSA",
            "use": "sig",
            "alg": "RS256",
            "kid": KID,
            "n": _b64u(_pub_numbers.n),
            "e": _b64u(_pub_numbers.e),
        }
    ],
}

# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------

app = FastAPI(title="ZukoIntel Stub IdP")

# One-shot code store: code -> {sub, email, name, nonce, client_id, redirect_uri, created}
CODES: Dict[str, Dict[str, Any]] = {}

# Demo users the stub knows about. Any email is accepted, but these are
# the ones shown on the login page for convenience.
DEMO_USERS = [
    {"email": "alice@mod.gov.ug",  "name": "Alice Nakato",  "sub": "alice-001",  "groups": ["Zuko-Admins"]},
    {"email": "bob@mod.gov.ug",    "name": "Bob Okello",    "sub": "bob-002",    "groups": ["Zuko-Approvers"]},
    {"email": "carol@mod.gov.ug",  "name": "Carol Auma",    "sub": "carol-003",  "groups": []},
]

SERVER_URL = ""  # set in main()

@app.get("/.well-known/openid-configuration")
async def discovery():
    return {
        "issuer": SERVER_URL,
        "authorization_endpoint": f"{SERVER_URL}/authorize",
        "token_endpoint": f"{SERVER_URL}/token",
        "jwks_uri": f"{SERVER_URL}/jwks",
        "response_types_supported": ["code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "scopes_supported": ["openid", "email", "profile"],
        "claims_supported": ["sub", "email", "name", "groups"],
    }


@app.get("/jwks")
async def jwks():
    return JWKS


@app.get("/authorize")
async def authorize(
    response_type: str,
    client_id: str,
    redirect_uri: str,
    state: str,
    nonce: str,
    scope: str = "openid email profile",
):
    if response_type != "code":
        return JSONResponse({"error": "unsupported_response_type"}, status_code=400)

    # Render a simple login picker.
    buttons = "".join(
        f'''<form method="post" action="/authorize/approve" style="margin:8px 0">
            <input type="hidden" name="client_id" value="{client_id}">
            <input type="hidden" name="redirect_uri" value="{redirect_uri}">
            <input type="hidden" name="state" value="{state}">
            <input type="hidden" name="nonce" value="{nonce}">
            <input type="hidden" name="email" value="{u['email']}">
            <input type="hidden" name="name" value="{u['name']}">
            <input type="hidden" name="sub" value="{u['sub']}">
            <input type="hidden" name="groups" value="{','.join(u['groups'])}">
            <button type="submit" style="
                width:100%; padding:12px; margin-top:8px;
                background:#059669; color:white; border:none;
                border-radius:6px; font-size:14px; cursor:pointer;">
                Continue as <strong>{u['name']}</strong> &nbsp; <span style="opacity:.8">{u['email']}</span>
            </button>
        </form>'''
        for u in DEMO_USERS
    )

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Stub IdP — Sign in</title></head>
<body style="font-family:system-ui;background:#0f172a;color:#e2e8f0;
             display:flex;align-items:center;justify-content:center;
             height:100vh;margin:0;">
  <div style="background:#1e293b;padding:32px;border-radius:12px;
              width:360px;box-shadow:0 8px 32px rgba(0,0,0,.5);">
    <div style="text-align:center;margin-bottom:24px;">
      <div style="font-size:20px;font-weight:600;color:#34d399;">Stub IdP</div>
      <div style="font-size:12px;color:#94a3b8;margin-top:4px;">ZukoIntel demo only</div>
    </div>
    <div style="font-size:13px;color:#94a3b8;margin-bottom:8px;">
      Choose a demo identity:
    </div>
    {buttons}
  </div>
</body></html>"""
    return HTMLResponse(html)


@app.post("/authorize/approve")
async def approve(
    client_id: str = Form(...),
    redirect_uri: str = Form(...),
    state: str = Form(...),
    nonce: str = Form(...),
    email: str = Form(...),
    name: str = Form(...),
    sub: str = Form(...),
    groups: str = Form(""),
):
    code = secrets.token_urlsafe(32)
    CODES[code] = {
        "sub": sub,
        "email": email,
        "name": name,
        "groups": [g for g in groups.split(",") if g],
        "nonce": nonce,
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "created": time.time(),
    }
    qs = urlencode({"code": code, "state": state})
    sep = "&" if "?" in redirect_uri else "?"
    return RedirectResponse(f"{redirect_uri}{sep}{qs}", status_code=302)


@app.post("/token")
async def token(
    grant_type: str = Form(...),
    code: str = Form(...),
    redirect_uri: str = Form(...),
    client_id: str = Form(...),
    client_secret: str = Form(...),
):
    if grant_type != "authorization_code":
        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)

    entry = CODES.pop(code, None)
    if entry is None:
        return JSONResponse({"error": "invalid_grant"}, status_code=400)

    # Purge stale codes so the dict cannot grow unbounded.
    now = time.time()
    for c in [k for k, v in CODES.items() if (now - v["created"]) > 600]:
        CODES.pop(c, None)

    now_i = int(time.time())
    claims = {
        "iss": SERVER_URL,
        "sub": entry["sub"],
        "aud": client_id,
        "iat": now_i,
        "exp": now_i + 3600,
        "email": entry["email"],
        "email_verified": True,
        "name": entry["name"],
        "preferred_username": entry["email"],
        "nonce": entry["nonce"],
    }
    if entry["groups"]:
        claims["groups"] = entry["groups"]

    id_token = jwt.encode(
        claims, _priv_pem, algorithm="RS256",
        headers={"kid": KID},
    )
    access_token = secrets.token_urlsafe(32)
    return {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": 3600,
        "id_token": id_token,
    }


@app.get("/")
async def root():
    return {"stub_idp": True, "issuer": SERVER_URL,
            "endpoints": ["/.well-known/openid-configuration",
                          "/authorize", "/token", "/jwks"]}


def main():
    global SERVER_URL
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9999)
    args = ap.parse_args()

    SERVER_URL = f"http://{args.host}:{args.port}"

    import uvicorn
    print(f"[stub-idp] listening on {SERVER_URL}")
    print(f"[stub-idp] discovery: {SERVER_URL}/.well-known/openid-configuration")
    print(f"[stub-idp] configure ZukoIntel with:")
    print(f'           issuer:       {SERVER_URL}')
    print(f'           redirect_uri: http://localhost:8001/auth/sso/callback')
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
