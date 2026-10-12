import uuid
from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel
import os

from backend.database import get_db
from backend.services.ws_ticket_service import ws_ticket_service
from backend.services.auth_rate_limiter import login_limiter
from backend.models import User

router = APIRouter()

# Use pbkdf2_sha256 instead of bcrypt (more compatible with Python 3.12)
pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login")

SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key")
ALGORITHM = os.getenv("ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", 30))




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
    role: str = "operator"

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
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=15)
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
        if username is None:
            raise credentials_exception
        token_data = TokenData(username=username)
    except JWTError:
        raise credentials_exception
    user = get_user(db, token_data.username)
    if user is None:
        raise credentials_exception
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return user

@router.post("/auth/register", response_model=UserOut)
def register(user_data: UserCreate, db: Session = Depends(get_db)):
    validate_password_strength(user_data.password)
    existing = get_user(db, user_data.username)
    if existing:
        raise HTTPException(status_code=400, detail="Username already registered")
    hashed = get_password_hash(user_data.password)
    new_user = User(
        id=str(uuid.uuid4()),
        username=user_data.username,
        hashed_password=hashed,
        role=user_data.role,
        is_active=1
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return UserOut(username=new_user.username, role=new_user.role, is_active=bool(new_user.is_active))

@router.post("/auth/login", response_model=Token)
def login(form_data: OAuth2PasswordRequestForm = Depends(),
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
