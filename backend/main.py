import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from backend.middleware.security_headers import SecurityHeadersMiddleware
from backend.services.endpoint_rate_limiter import endpoint_rate_limiter

from backend.database import engine, Base
from backend.routes import health, missions, sandbox, agent, auth, approval, simulation, missions_new, audit, perception, reaction_policy, reactive, decision_audit, policy, fleet, tracks, compliance, system, nations, i18n, sso_admin, effectors
from backend.config import settings

# Import models so they are registered with Base
from backend import models
from backend.services.simulation_service import simulation_manager
from backend.services.recovery_service import recovery_service
from backend.services.perception_watcher import perception_watcher
from backend.services.mavlink_service import mavlink_service
from sqlalchemy.exc import OperationalError as _OperationalError


async def _with_db_retry(name, fn, attempts=5, initial_delay=1.0, cap=10.0):
    """
    Run `fn()` in a worker thread, retrying with exponential backoff if
    the database is unreachable. Returns fn()'s value on success, or
    None if every attempt failed with OperationalError. Never raises
    OperationalError. Never blocks the event loop.
    """
    delay = initial_delay
    for i in range(1, attempts + 1):
        try:
            return await asyncio.to_thread(fn)
        except _OperationalError as e:
            if i == attempts:
                print(
                    f"[startup] {name}: DB unreachable after {attempts} attempts "
                    f"\u2014 continuing without it",
                    flush=True,
                )
                return None
            print(
                f"[startup] {name}: DB unreachable (attempt {i}/{attempts}) "
                f"\u2014 retrying in {delay:.0f}s",
                flush=True,
            )
            await asyncio.sleep(delay)
            delay = min(delay * 2, cap)
    return None


@asynccontextmanager
async def lifespan(app: FastAPI):    # Startup: rehydrate vehicles from DB. Retry briefly with backoff if
    # the DB is still coming up. Continue without it if it never responds;
    # background loops fail-soft and recover automatically.
    count = await _with_db_retry(
        "Vehicle rehydration", simulation_manager.load_from_db,
    )
    if count is not None:
        print(f"[startup] Rehydrated {count} vehicles from DB", flush=True)

    def _load_fleets():
        from backend.services.fleet_service import fleet_service
        return fleet_service.load_all()

    # Reattach MAVLink bridges for vehicles loaded from the DB. Bridges are
    # created only on vehicle creation, so without this every rehydrated
    # vehicle reports "no bridge" after a restart.
    try:
        attached = 0
        for vid in simulation_manager.list_vehicles():
            v = simulation_manager.get_vehicle(vid)
            if v is not None:
                await mavlink_service.attach(v)
                attached += 1
        if attached:
            print(f"[startup] Reattached {attached} MAVLink bridge(s)", flush=True)
    except Exception as e:
        print(f"[startup] MAVLink reattach failed: {e}", flush=True)

    fleet_count = await _with_db_retry("Fleet rehydration", _load_fleets)
    if fleet_count is not None:
        print(f"[startup] Rehydrated {fleet_count} fleets from DB", flush=True)

    def _seed_policies():
        from backend.services.policy_service import policy_service
        from backend.database import SessionLocal
        db = SessionLocal()
        try:
            return policy_service.seed_from_defaults(db)
        finally:
            db.close()

    created = await _with_db_retry("Policy seeding", _seed_policies)
    if created is not None:
        print(f"[startup] Seeded {created} new policies", flush=True)

    recovered = await _with_db_retry(
        "Mission recovery", recovery_service.recover_orphaned_missions,
    )
    if recovered is not None:
        print(f"[startup] Recovered {len(recovered)} orphaned missions", flush=True)
        for r in recovered:
            print(
                f"           - {r['mission_id']} ({r['name']}): {r['reason']}",
                flush=True,
            )

    def _bootstrap_tenant():
        from backend.services.tenant_service import tenant_service
        from backend.database import SessionLocal
        db = SessionLocal()
        try:
            return tenant_service.ensure_default(db)
        finally:
            db.close()

    default_t = await _with_db_retry("Tenant bootstrap", _bootstrap_tenant)
    if default_t is not None:
        print(
            f"[startup] Default tenant: {default_t.code} ({default_t.display_name})",
            flush=True,
        )

    def _ensure_principal():
        from backend.services.principal_service import ensure_system_principal
        from backend.database import SessionLocal
        db = SessionLocal()
        try:
            return ensure_system_principal(db).username
        finally:
            db.close()

    principal = await _with_db_retry("Service principal", _ensure_principal)
    if principal:
        print(f"[startup] Service principal ready: {principal}", flush=True)

    # Read air-gap mode from environment (must be first — services read it)
    try:
        from src.system.airgap import airgap
        airgap.read_env()
        if airgap.enabled:
            print("[startup] AIR-GAP MODE ENABLED — no external network calls will be attempted", flush=True)
            print("[startup]   blocked services: weather, airspace, llm_advisor", flush=True)
        else:
            print("[startup] Air-gap mode: disabled", flush=True)
    except Exception as e:
        print(f"[startup] Air-gap configuration failed: {e}", flush=True)

    # Configure C2 integration from environment
    try:
        from src.c2 import setup_from_env
        setup_from_env()
        print("[startup] C2 dispatcher configured", flush=True)
    except Exception as e:
        print(f"[startup] C2 configuration failed: {e}", flush=True)

    # Launch the perception watcher
    try:
        await perception_watcher.start()
        print("[startup] Perception watcher started", flush=True)
    except Exception as e:
        print(f"[startup] Perception watcher failed to start: {e}", flush=True)

    # Launch track maintenance
    try:
        from backend.services.track_maintenance import track_maintenance
        await track_maintenance.start()
        print("[startup] Track maintenance started", flush=True)
    except Exception as e:
        print(f"[startup] Track maintenance failed to start: {e}", flush=True)

    # Endpoint rate limiter: load persisted buckets, start flush task
    try:
        from backend.services.endpoint_rate_limiter import endpoint_rate_limiter
        await endpoint_rate_limiter.load_from_db()
        await endpoint_rate_limiter.start_flush_loop()
    except Exception as e:
        print(f"[startup] Endpoint rate limiter setup failed: {e}", flush=True)

    # Launch the simulation tick loop
    task = asyncio.create_task(simulation_manager.start_loop(tick_interval=0.1))
    try:
        yield
    finally:
        # Shutdown
        try:
            from backend.services.endpoint_rate_limiter import endpoint_rate_limiter
            await endpoint_rate_limiter.stop_flush_loop()
        except Exception:
            pass
        await perception_watcher.stop()
        try:
            from backend.services.track_maintenance import track_maintenance
            await track_maintenance.stop()
        except Exception:
            pass
        simulation_manager.stop()
        task.cancel()
        try:
            await mavlink_service.shutdown()
        except Exception:
            pass


# Verify the database schema is at the latest Alembic revision.
# In dev, we warn instead of crashing so the app is easy to bootstrapped.
# In prod, set SKIP_SCHEMA_CHECK=0 to hard-fail on a stale schema.
def _check_schema_revision():
    import os as _os
    skip = _os.getenv("SKIP_SCHEMA_CHECK", "1").lower() in ("1", "true", "yes")
    if skip:
        return
    try:
        from alembic.config import Config as _AConfig
        from alembic.script import ScriptDirectory
        from alembic.runtime.migration import MigrationContext
        cfg = _AConfig("alembic.ini")
        script = ScriptDirectory.from_config(cfg)
        head = script.get_current_head()
        with engine.connect() as conn:
            ctx = MigrationContext.configure(conn)
            current = ctx.get_current_revision()
        if current != head:
            raise RuntimeError(
                f"Database schema is stale. Current: {current}, Head: {head}. "
                f"Run: alembic upgrade head"
            )
    except Exception as e:
        raise RuntimeError(f"Schema check failed: {e}") from e


_check_schema_revision()

# NOTE: schema is managed by Alembic. Do NOT call Base.metadata.create_all here.
# For a fresh clone: `alembic upgrade head`

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    debug=settings.DEBUG,
    lifespan=lifespan,
)

# Refuse to start in production with dev-default secrets or wildcard CORS.
# No-op when DEBUG=true.
settings.validate_for_production()

_origins = [o.strip() for o in settings.ALLOWED_ORIGINS.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# Security headers on every response
app.add_middleware(SecurityHeadersMiddleware)

# Phase 12.2b — resolve the caller's tenant from the JWT and attach
# it to request.state for downstream dependencies.
from backend.middleware.tenant import TenantMiddleware
app.add_middleware(TenantMiddleware)

# General endpoint rate limiting (per user, per category)
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse


class EndpointRateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        # Skip for auth endpoints (they have their own limiter) and health
        path = request.url.path
        if path.startswith("/auth") or path.startswith("/health") or path.startswith("/docs") or path.startswith("/openapi"):
            return await call_next(request)

        # Extract username from JWT if present
        username = None
        auth_header = request.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:]
            try:
                from jose import jwt as _jwt
                from backend.config import settings as _s
                payload = _jwt.decode(token, _s.SECRET_KEY, algorithms=[_s.ALGORITHM])
                username = payload.get("sub")
            except Exception:
                pass

        if username:
            allowed, retry_after = endpoint_rate_limiter.check(username, path)
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    content={"detail": f"Rate limit exceeded. Retry in {retry_after}s."},
                    headers={"Retry-After": str(retry_after)},
                )

        return await call_next(request)


app.add_middleware(EndpointRateLimitMiddleware)

app.include_router(health.router, tags=["Health"])
app.include_router(missions.router, tags=["Missions"])
app.include_router(sandbox.router, tags=["Sandbox"])
app.include_router(agent.router, tags=["Agent"])
app.include_router(auth.router, tags=["Authentication"])
app.include_router(approval.router, tags=["Approval"])
app.include_router(simulation.router, tags=["Simulation"])
app.include_router(missions_new.router, tags=["Missions-v2"])
app.include_router(audit.router, tags=["Audit"])
app.include_router(perception.router, tags=["Perception"])
app.include_router(reaction_policy.router, tags=["Reaction Policy"])
app.include_router(reactive.router, tags=["Reactive Planning"])
app.include_router(decision_audit.router, tags=["Decision Audit"])
app.include_router(policy.router, tags=["Policy"])
app.include_router(fleet.router, tags=["Fleet"])
app.include_router(tracks.router, tags=["Tracks"])
app.include_router(compliance.router, tags=["Compliance"])
app.include_router(system.router, tags=["System"])
app.include_router(nations.router, tags=["Nations"])
app.include_router(i18n.router, tags=["I18n"])
app.include_router(sso_admin.router, tags=["SSO Admin"])
app.include_router(effectors.router, tags=["Effectors"])


@app.get("/")
async def root():
    return {"message": f"{settings.APP_NAME} API", "status": "operational"}
