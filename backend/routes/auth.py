import uuid
from fastapi import APIRouter, Depends, HTTPException, status, Request, Form
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
import pyotp
from backend.services.crypto import get_cipher, CipherError
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel
from typing import Optional, Dict, List, Any
import os

from backend.database import get_db
from backend.services.ws_ticket_service import ws_ticket_service
from backend.services.auth_rate_limiter import login_limiter
from backend.models import User, SSOConfig, Tenant, RevokedToken
from src.util.time import utcnow
from backend.services.sso_service import sso_service, SSOServiceError
from src.governance.audit_logger import AuditLogger
from src.sso import oidc_service, state_store, OIDCError
from src.util.time import utcnow

router = APIRouter()

# Use pbkdf2_sha256 instead of bcrypt (more compatible with Python 3.12)
pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login")

from backend.config import settings

# Single source of truth. Do NOT re-read these from os.getenv here;
# the rate limiter, tenant middleware, and this module must sign and
# verify with the same key.
SECRET_KEY = settings.SECRET_KEY
ALGORITHM = settings.ALGORITHM
ACCESS_TOKEN_EXPIRE_MINUTES = settings.ACCESS_TOKEN_EXPIRE_MINUTES




def validate_password_strength(password: str) -> None:
    """Raise HTTPException(400) if the password doesn't meet policy."""
    import re as _re
    if len(password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters")
    if not _re.search(r"[A-Z]", password):
        raise HTTPException(400, "Password must contain an uppercase letter")
    if not _re.search(r"[a-z]", password):
        raise HTTPException(400, "Password must contain a lowercase letter")
    if not _re.search(r"[0-9]", password):
        raise HTTPException(400, "Password must contain a digit")

class UserCreate(BaseModel):
    username: str
    password: str

class UserOut(BaseModel):
    username: str
    role: str
    is_active: bool

class Token(BaseModel):
    access_token: str
    token_type: str

class TokenData(BaseModel):
    username: str

def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password):
    return pwd_context.hash(password)

def create_access_token(data: dict, expires_delta: timedelta = None):
    to_encode = data.copy()
    if expires_delta:
        expire = utcnow() + expires_delta
    else:
        expire = utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

def get_user(db: Session, username: str):
    return db.query(User).filter(User.username == username).first()

async def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        jti: str = payload.get("jti")

        if username is None:
            raise credentials_exception

        # Check if the token has been revoked (only if jti is present)
        if jti:
            revoked = db.query(RevokedToken).filter(RevokedToken.jti == jti).first()
            if revoked:
                raise credentials_exception

        token_data = TokenData(username=username)
    except JWTError:
        # Never log token material, not even a prefix: logs are shipped,
        # archived, and read by people who should not hold credentials.
        raise credentials_exception
    user = get_user(db, token_data.username)
    if user is None:
        raise credentials_exception
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return user

@router.post("/auth/register", response_model=UserOut)
def register(user_data: UserCreate, db: Session = Depends(get_db)):
    # Validate the password shape regardless of whether the username
    # already exists. This keeps the response timing roughly constant.
    validate_password_strength(user_data.password)

    existing = get_user(db, user_data.username)
    if existing:
        # Do NOT reveal that the username is taken. Log internally and
        # return the same shape a successful registration returns.
        AuditLogger.log("AUTH_REGISTER_DUPLICATE_USERNAME", {
            "username": user_data.username,
        })
        return UserOut(
            username=user_data.username,
            role="operator",
            is_active=True,
        )

    hashed = get_password_hash(user_data.password)
    new_user = User(
        id=str(uuid.uuid4()),
        username=user_data.username,
        hashed_password=hashed,
        # Self-registration must never confer a privileged role.
        role="operator",
        is_active=1
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    AuditLogger.log("AUTH_REGISTER_NEW_USER", {
        "username": new_user.username,
        "role": new_user.role,
    })

    return UserOut(
        username=new_user.username,
        role=new_user.role,
        is_active=bool(new_user.is_active),
    )

@router.post("/auth/login", response_model=Token)
def login(form_data: OAuth2PasswordRequestForm = Depends(),
          totp_code: str = Form(None),
          request: Request = None,
          db: Session = Depends(get_db)):
    # Determine client IP
    client_ip = "unknown"
    if request is not None:
        client_ip = request.client.host if request.client else "unknown"

    # Check lockout first
    locked, remaining = login_limiter.is_locked_out(form_data.username, client_ip)
    if locked:
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed attempts. Try again in {remaining} seconds.",
        )

    user = get_user(db, form_data.username)
    if not user or not verify_password(form_data.password, user.hashed_password):
        login_limiter.record_failure(form_data.username, client_ip)
        raise HTTPException(status_code=401, detail="Incorrect username or password")
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")

    # MFA Verification
    if user.mfa_enabled:
        if not totp_code:
            raise HTTPException(status_code=401, detail="MFA code required")

        try:
            secret = get_cipher().decrypt(user.mfa_secret)
        except CipherError:
            raise HTTPException(status_code=500, detail="MFA configuration error")

        totp = pyotp.TOTP(secret)
        if not totp.verify(totp_code):
            login_limiter.record_failure(form_data.username, client_ip)
            raise HTTPException(status_code=401, detail="Invalid MFA code")

    # Clear any failures on success
    login_limiter.record_success(form_data.username, client_ip)

    # Phase 12.2 — include tenant claim in the JWT so downstream
    # middleware can resolve the caller's tenant without a DB lookup.
    # If the user has no tenant assigned (legacy account), fall back
    # to the default tenant so single-tenant installs keep working.
    from backend.models import Tenant
    from src.tenancy.context import DEFAULT_TENANT_CODE

    tenant_id = getattr(user, "tenant_id", None)
    tenant_code = None

    if tenant_id:
        t = db.query(Tenant).filter(Tenant.id == tenant_id).first()
        if t is not None:
            tenant_code = t.code

    if tenant_code is None:
        default_t = (
            db.query(Tenant)
            .filter(Tenant.code == DEFAULT_TENANT_CODE)
            .first()
        )
        if default_t is not None:
            tenant_id = default_t.id
            tenant_code = default_t.code

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={
            "sub": user.username,
            "role": user.role,
            "tenant_id": tenant_id,
            "tenant": tenant_code,
        },
        expires_delta=access_token_expires,
    )
    return {"access_token": access_token, "token_type": "bearer"}

@router.get("/auth/me", response_model=UserOut)
def read_users_me(current_user: User = Depends(get_current_user)):
    return UserOut(username=current_user.username, role=current_user.role, is_active=bool(current_user.is_active))

class WSTicket(BaseModel):
    ticket: str
    expires_in: int


@router.post("/auth/ws-ticket", response_model=WSTicket)
def create_ws_ticket(current_user: User = Depends(get_current_user)):
    """
    Issue a short-lived single-use ticket for WebSocket authentication.
    Use the ticket in the WS URL: /path/to/ws?ticket=<ticket>
    """
    ticket, ttl = ws_ticket_service.issue(current_user.username)
    return WSTicket(ticket=ticket, expires_in=ttl)

# ===========================================================================
# Phase 12.4 — SSO (OIDC) endpoints
# ===========================================================================

from fastapi.responses import RedirectResponse


@router.get("/auth/sso/providers")
def sso_providers(db: Session = Depends(get_db)):
    """
    Public — the login page needs to know which IdPs are available.
    Returns the display names only; no secrets.
    """
    configs = sso_service.list_active_configs(db)
    return {
        "providers": [
            {
                "id": c.id,
                "display_name": c.display_name,
                "email_domain": c.email_domain,
            }
            for c in configs
        ]
    }


class SSOStartRequest(BaseModel):
    email: Optional[str] = None
    config_id: Optional[str] = None


@router.get("/auth/sso/start")
async def sso_start(
    email: Optional[str] = None,
    config_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """
    Kick off the OIDC flow. Resolve the config either from an explicit
    config_id or by matching the email domain. Redirect to the IdP's
    authorization endpoint with a fresh state + nonce.
    """
    config: Optional[SSOConfig] = None
    if config_id:
        config = sso_service.get_config(db, config_id)
    elif email:
        config = sso_service.find_config_by_domain(db, email)

    if config is None or not config.active:
        raise HTTPException(404, "No SSO provider matched")

    # Discovery
    try:
        doc = await oidc_service.discover(config.issuer)
    except OIDCError as e:
        raise HTTPException(502, f"SSO provider unavailable: {e}")

    # Create state + nonce
    pending = state_store.create(config.id)

    # Build redirect
    authorize_url = oidc_service.build_authorize_url(
        doc=doc,
        client_id=config.client_id,
        redirect_uri=config.redirect_uri,
        state=pending.state,
        nonce=pending.nonce,
    )
    return RedirectResponse(authorize_url, status_code=302)


@router.get("/auth/sso/callback")
async def sso_callback(
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    error_description: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """
    Receive the IdP's callback. Validate state, exchange the code,
    verify the ID token, find-or-create the user, issue a ZukoIntel JWT.
    """
    if error:
        raise HTTPException(400, f"SSO error: {error}: {error_description or ''}")
    if not code or not state:
        raise HTTPException(400, "Missing code or state")

    pending = state_store.consume(state)
    if pending is None:
        raise HTTPException(400, "Invalid or expired state")

    config = sso_service.get_config(db, pending.config_id)
    if config is None or not config.active:
        raise HTTPException(400, "SSO config no longer active")

    # Decrypt the IdP client secret (stored encrypted at rest).
    try:
        from backend.services.crypto import get_cipher, CipherError
        client_secret = get_cipher().decrypt(config.client_secret)
    except CipherError as e:
        raise HTTPException(500, f"SSO config decryption failed: {e}")

    # Discovery
    try:
        doc = await oidc_service.discover(config.issuer)
    except OIDCError as e:
        raise HTTPException(502, f"SSO provider unavailable: {e}")

    # Exchange code for tokens
    try:
        tokens = await oidc_service.exchange_code(
            doc=doc,
            client_id=config.client_id,
            client_secret=client_secret,
            redirect_uri=config.redirect_uri,
            code=code,
        )
    except OIDCError as e:
        raise HTTPException(401, f"Token exchange failed: {e}")

    id_token = tokens.get("id_token")
    if not id_token:
        raise HTTPException(401, "IdP did not return an id_token")

    # Verify
    try:
        claims = await oidc_service.verify_id_token(
            doc=doc,
            id_token=id_token,
            audience=config.client_id,
            nonce=pending.nonce,
            issuer=config.issuer,
        )
    except OIDCError as e:
        raise HTTPException(401, f"ID token verification failed: {e}")

    # Find or create local user
    try:
        user = sso_service.find_or_create_user(db, config, claims)
    except SSOServiceError as e:
        raise HTTPException(403, str(e))

    if not user.is_active:
        raise HTTPException(400, "Inactive user")

    # Issue ZukoIntel JWT — same shape as the local login path.
    tenant_code = None
    if user.tenant_id:
        t = db.query(Tenant).filter(Tenant.id == user.tenant_id).first()
        if t is not None:
            tenant_code = t.code

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={
            "sub": user.username,
            "role": user.role,
            "tenant_id": user.tenant_id,
            "tenant": tenant_code,
            "auth_source": "sso",
        },
        expires_delta=access_token_expires,
    )

    # Redirect to frontend callback handler
    # The frontend reads ?token= and stores it.
    from urllib.parse import urlencode
    from backend.config import settings as _s
    frontend_base = _s.ALLOWED_ORIGINS.split(",")[0].strip() or "http://localhost:5173"
    qs = urlencode({"token": access_token, "provider": config.display_name})
    return RedirectResponse(f"{frontend_base}/sso/callback?{qs}", status_code=302)

class LogoutResponse(BaseModel):
    message: str

@router.post("/auth/logout", response_model=LogoutResponse)
def logout(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    """
    Revoke the current JWT by adding its unique ID (jti) to the blocklist.
    """
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        jti = payload.get("jti")
        exp = payload.get("exp")

        if jti and exp:
            expires_at = datetime.utcfromtimestamp(exp)

            # Add to blocklist if not already there
            existing = db.query(RevokedToken).filter(RevokedToken.jti == jti).first()
            if not existing:
                revoked = RevokedToken(jti=jti, expires_at=expires_at)
                db.add(revoked)
                db.commit()

    except JWTError:
        # If the token is invalid, it's already useless. Just return.
        pass

    return {"message": "Logged out"}

# ===========================================================================
# MFA Endpoints
# ===========================================================================

class MFASetupResponse(BaseModel):
    secret: str
    provisioning_uri: str

class MFAReauthRequest(BaseModel):
    password: str
    totp_code: Optional[str] = None

def _verify_mfa_reauth(user: User, body: MFAReauthRequest) -> None:
    if not verify_password(body.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Reauthentication failed")
    if user.mfa_enabled:
        if not body.totp_code:
            raise HTTPException(status_code=401, detail="MFA code required")
        try:
            secret = get_cipher().decrypt(user.mfa_secret)
        except CipherError:
            raise HTTPException(status_code=500, detail="MFA configuration error")
        if not secret or not pyotp.TOTP(secret).verify(body.totp_code):
            raise HTTPException(status_code=401, detail="Reauthentication failed")

@router.post("/auth/mfa/setup", response_model=MFASetupResponse)
def mfa_setup(body: MFAReauthRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Generate a new TOTP secret and return the provisioning URI for a QR code."""
    _verify_mfa_reauth(current_user, body)
    secret = pyotp.random_base32()
    uri = pyotp.totp.TOTP(secret).provisioning_uri(
        name=current_user.username, issuer_name="ZukoIntel"
    )

    try:
        enc_secret = get_cipher().encrypt(secret)
    except CipherError as e:
        raise HTTPException(500, f"Encryption failed: {e}")

    # Save the secret (but do not enable it yet)
    current_user.mfa_secret = enc_secret
    db.commit()

    return {"secret": secret, "provisioning_uri": uri}

class MFAVerifyRequest(BaseModel):
    totp_code: str

@router.post("/auth/mfa/enable")
def mfa_enable(body: MFAVerifyRequest, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Verify the first code and turn on MFA for this user."""
    client_ip = request.client.host if request.client else "unknown"
    locked, remaining = login_limiter.is_locked_out(current_user.username, client_ip)
    if locked:
        raise HTTPException(429, f"Too many failed attempts. Try again in {remaining} seconds.")
    if not current_user.mfa_secret:
        raise HTTPException(400, "MFA setup not initiated")

    try:
        secret = get_cipher().decrypt(current_user.mfa_secret)
    except CipherError:
        raise HTTPException(500, "MFA configuration error")

    totp = pyotp.TOTP(secret)
    if not totp.verify(body.totp_code):
        login_limiter.record_failure(current_user.username, client_ip)
        raise HTTPException(400, "Invalid code")

    login_limiter.record_success(current_user.username, client_ip)

    current_user.mfa_enabled = 1
    db.commit()
    return {"message": "MFA enabled successfully"}

@router.post("/auth/mfa/disable")
def mfa_disable(body: MFAReauthRequest, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Turn off MFA only after password and enabled-factor verification."""
    client_ip = request.client.host if request.client else "unknown"
    locked, remaining = login_limiter.is_locked_out(current_user.username, client_ip)
    if locked:
        raise HTTPException(429, f"Too many failed attempts. Try again in {remaining} seconds.")
    try:
        _verify_mfa_reauth(current_user, body)
    except HTTPException as exc:
        if exc.status_code == 401:
            login_limiter.record_failure(current_user.username, client_ip)
        raise
    login_limiter.record_success(current_user.username, client_ip)
    current_user.mfa_enabled = 0
    current_user.mfa_secret = None
    db.commit()
    return {"message": "MFA disabled"}
