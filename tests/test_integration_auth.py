import uuid
import pytest


pytestmark = pytest.mark.asyncio


async def test_register_new_user(client):
    username = f"reg_{uuid.uuid4().hex[:8]}"
    r = await client.post("/auth/register", json={
        "username": username,
        "password": "Secret123",
        "role": "operator",
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["username"] == username
    assert data["role"] == "operator"
    assert data["is_active"] is True


async def test_register_duplicate_username_does_not_leak(client):
    """
    Registering the same username twice must not reveal that the
    username is taken. Both requests return 200 with an identical
    body shape; only one user is actually created.

    See Tier 0.5 in SECURITY.md.
    """
    username = f"dup_{uuid.uuid4().hex[:8]}"
    payload = {"username": username, "password": "Valid123", "role": "operator"}

    r1 = await client.post("/auth/register", json=payload)
    assert r1.status_code == 200
    body1 = r1.json()

    r2 = await client.post("/auth/register", json=payload)
    assert r2.status_code == 200, "duplicate must not reveal itself"
    body2 = r2.json()

    # Identical shape -> no enumeration oracle
    assert body1 == body2
    assert body1["username"] == username
    assert body1["role"] == "operator"
    assert body1["is_active"] is True

    # Only ONE user was actually created
    from backend.database import SessionLocal
    from backend.models import User
    db = SessionLocal()
    try:
        count = db.query(User).filter(User.username == username).count()
        assert count == 1, f"expected 1 user, found {count}"
    finally:
        db.close()


async def test_login_returns_token(client, admin_token):
    # admin_token fixture already logged in; verify it's a JWT
    parts = admin_token.split(".")
    assert len(parts) == 3  # header.payload.signature


async def test_login_wrong_password(client):
    r = await client.post(
        "/auth/login",
        data={"username": "nonexistent_user_xyz", "password": "wrong"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 401


async def test_me_without_token_returns_401(client):
    r = await client.get("/auth/me")
    assert r.status_code == 401


async def test_me_with_valid_token(client, admin_headers):
    r = await client.get("/auth/me", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["username"] == "test_admin"
    assert body["role"] == "admin"


async def test_login_rate_limit_kicks_in(client):
    username = f"ratelimit_{uuid.uuid4().hex[:8]}"

    # 5 failed attempts
    for _ in range(5):
        await client.post(
            "/auth/login",
            data={"username": username, "password": "bad"},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )

    # 6th attempt should be 429
    r = await client.post(
        "/auth/login",
        data={"username": username, "password": "bad"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 429
    assert "too many" in r.json()["detail"].lower()
