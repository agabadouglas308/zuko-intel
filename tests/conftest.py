"""
Pytest configuration and shared fixtures.

Critical: environment variables are set at MODULE LOAD time — before any
backend module is imported — so the backend picks up the test config.
"""

import os
import sys

# ---------------------------------------------------------------------------
# 1. Force test-only configuration BEFORE any backend import
# ---------------------------------------------------------------------------
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, ".."))
sys.path.insert(0, _ROOT)

# Use an on-disk SQLite file (shared across connections) for integration tests
_TEST_DB = "/tmp/zuko_test.db"
if os.path.exists(_TEST_DB):
    try:
        os.remove(_TEST_DB)
    except Exception:
        pass

os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB}"
os.environ["BYPASS_LOW_RISK_APPROVAL"] = "0"
os.environ["DEBUG"] = "true"
os.environ["AIRGAP_MODE"] = "1"
os.environ["SKIP_SCHEMA_CHECK"] = "1"
os.environ.setdefault("GROQ_API_KEY", "test-key-not-used")
os.environ.setdefault("SECRET_KEY", "test-secret-do-not-use-in-prod")
os.environ.setdefault("LOGIN_LOCKOUT_SECONDS", "5")

# ---------------------------------------------------------------------------
# 2. Now safe to import backend modules
# ---------------------------------------------------------------------------
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
import httpx  # noqa: E402

from backend.database import Base, engine, SessionLocal  # noqa: E402
from backend.models import User  # noqa: E402
from backend.routes.auth import get_password_hash  # noqa: E402


# ---------------------------------------------------------------------------
# 3. Session-scoped: ensure schema exists
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session", autouse=True)
def _ensure_schema():
    # Create tables (idempotent).
    Base.metadata.create_all(bind=engine)

    # Seed built-in policies so tests that expect them pass. This mirrors
    # what the FastAPI lifespan does in production.
    try:
        from backend.database import SessionLocal
        from backend.services.policy_service import policy_service
        db = SessionLocal()
        try:
            policy_service.seed_from_defaults(db)
        finally:
            db.close()
    except Exception:
        pass

    # Phase 12.2b — ensure the default tenant exists in the test DB.
    # The ASGITransport used by the test client does not run the FastAPI
    # lifespan, so we mirror the tenant bootstrap here.
    try:
        from backend.database import SessionLocal
        from backend.services.tenant_service import tenant_service
        db = SessionLocal()
        try:
            tenant_service.ensure_default(db)
        finally:
            db.close()
    except Exception:
        pass

    yield


# ---------------------------------------------------------------------------
# 4. Per-test: reset in-memory singletons that persist across tests
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def reset_singletons():
    # Reset login limiter (memory + DB)
    try:
        from backend.services.auth_rate_limiter import login_limiter
        login_limiter.reset_all()
    except Exception:
        try:
            login_limiter._failures.clear()
            login_limiter._locked_until.clear()
        except Exception:
            pass

    # Reset endpoint limiter memory
    try:
        from backend.services.endpoint_rate_limiter import endpoint_rate_limiter
        endpoint_rate_limiter.reset_all()
    except Exception:
        pass

    # Reset simulation vehicles
    try:
        from backend.services.simulation_service import simulation_manager
        simulation_manager.vehicles.clear()
    except Exception:
        pass

    # Reset MCE flags
    try:
        from backend.services.mce_service import mce_service
        mce_service._running_missions.clear()
        mce_service._paused.clear()
        mce_service._aborted.clear()
    except Exception:
        pass

    yield


# ---------------------------------------------------------------------------
# 5. Mock external services so tests don't hit the network
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def mock_external_services(monkeypatch):
    async def fake_weather(*args, **kwargs):
        return {
            "temperature_c": 20.0,
            "humidity_pct": 50.0,
            "wind_speed_mps": 2.0,
            "wind_direction_deg": 90.0,
            "wind_north_mps": 0.0,
            "wind_east_mps": -2.0,
            "visibility_m": 10000.0,
            "source": "test",
            "fetched_at": 0.0,
        }
    async def fake_airports(*args, **kwargs):
        return []
    def fake_zones():
        return []
    def fake_solar(*args, **kwargs):
        return {
            "is_daylight": True,
            "sun_elevation_deg": 45.0,
            "sunrise": None,
            "sunset": None,
            "solar_noon": None,
            "day_length_hours": 12.0,
            "irradiance_wm2": 700.0,
            "source": "test",
            "computed_at": 0.0,
        }
    monkeypatch.setattr(
        "backend.services.weather_service.weather_service.get", fake_weather
    )
    monkeypatch.setattr(
        "backend.services.airspace_service.airspace_service.get_airports", fake_airports
    )
    monkeypatch.setattr(
        "backend.services.airspace_service.airspace_service.get_zones", fake_zones
    )
    monkeypatch.setattr(
        "backend.services.solar_service.solar_service.get", fake_solar
    )


# ---------------------------------------------------------------------------
# 6. Mock MAVLink so UDP sockets aren't bound during tests
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def mock_mavlink_service(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    bridge = MagicMock()
    bridge.info.return_value = {
        "vehicle_id": "test",
        "udp_port": 14550,
        "connection_string": "udpin:127.0.0.1:14550",
        "system_id": 1,
        "component_id": 1,
        "running": True,
        "armed": False,
        "origin": {"lat": 0.0, "lng": 0.0, "alt_msl": 0.0},
    }
    attach_mock = AsyncMock(return_value=bridge)
    detach_mock = AsyncMock(return_value=None)

    monkeypatch.setattr(
        "backend.routes.simulation.mavlink_service.attach", attach_mock
    )
    monkeypatch.setattr(
        "backend.routes.simulation.mavlink_service.detach", detach_mock
    )


# ---------------------------------------------------------------------------
# 7. FastAPI test client
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture
async def client():
    """In-process HTTP client against the real FastAPI app (no lifespan)."""
    from backend.main import app
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


# ---------------------------------------------------------------------------
# 8. User + token fixtures
# ---------------------------------------------------------------------------
def _create_user(username: str, password: str, role: str):
    db = SessionLocal()
    try:
        # Look up the default tenant to stamp on new users.
        from backend.services.tenant_service import tenant_service
        from src.tenancy.context import DEFAULT_TENANT_CODE
        default_t = tenant_service.get_by_code(db, DEFAULT_TENANT_CODE)

        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                id=f"test-{username}",
                username=username,
                hashed_password=get_password_hash(password),
                role=role,
                is_active=1,
                tenant_id=default_t.id if default_t else None,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        elif user.tenant_id is None and default_t is not None:
            user.tenant_id = default_t.id
            db.commit()
            db.refresh(user)
        return user
    finally:
        db.close()


async def _login(client, username: str, password: str) -> str:
    r = await client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 200, f"Login failed: {r.status_code} {r.text}"
    return r.json()["access_token"]


@pytest_asyncio.fixture
async def admin_token(client) -> str:
    _create_user("test_admin", "admin123", "admin")
    return await _login(client, "test_admin", "admin123")


@pytest_asyncio.fixture
async def operator_token(client) -> str:
    _create_user("test_operator", "op123", "operator")
    return await _login(client, "test_operator", "op123")


@pytest_asyncio.fixture
async def approver_token(client) -> str:
    _create_user("test_approver", "ap123", "approver")
    return await _login(client, "test_approver", "ap123")


@pytest_asyncio.fixture
async def second_admin_token(client) -> str:
    """Separate admin identity for testing the four-eyes approval rule."""
    _create_user("test_second_admin", "admin456", "admin")
    return await _login(client, "test_second_admin", "admin456")


@pytest.fixture
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture
def operator_headers(operator_token):
    return {"Authorization": f"Bearer {operator_token}"}


@pytest.fixture
def approver_headers(approver_token):
    return {"Authorization": f"Bearer {approver_token}"}


@pytest_asyncio.fixture
async def commander_token(client) -> str:
    _create_user("test_commander", "cmd123", "commander")
    return await _login(client, "test_commander", "cmd123")


@pytest_asyncio.fixture
async def second_commander_token(client) -> str:
    _create_user("test_commander2", "cmd456", "commander")
    return await _login(client, "test_commander2", "cmd456")


@pytest.fixture
def commander_headers(commander_token):
    return {"Authorization": f"Bearer {commander_token}"}


@pytest.fixture
def second_commander_headers(second_commander_token):
    return {"Authorization": f"Bearer {second_commander_token}"}


@pytest.fixture
def second_admin_headers(second_admin_token):
    return {"Authorization": f"Bearer {second_admin_token}"}


# ---------------------------------------------------------------------------
# Raw DB session fixture for tests that bypass HTTP
# ---------------------------------------------------------------------------
@pytest.fixture
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
