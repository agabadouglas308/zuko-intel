import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.database import engine, Base
from backend.routes import health, missions, sandbox, agent, auth, approval, simulation, missions_new, audit
from backend.config import settings

# Import models so they are registered with Base
from backend import models
from backend.services.simulation_service import simulation_manager
from backend.services.recovery_service import recovery_service
from backend.services.mavlink_service import mavlink_service


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: rehydrate vehicles from DB before launching the tick loop
    try:
        count = simulation_manager.load_from_db()
        print(f"[startup] Rehydrated {count} vehicles from DB", flush=True)
    except Exception as e:
        print(f"[startup] Vehicle rehydration failed: {e}", flush=True)

    # Startup: recover orphaned missions left behind by a prior crash
    try:
        recovered = recovery_service.recover_orphaned_missions()
        print(f"[startup] Recovered {len(recovered)} orphaned missions", flush=True)
        for r in recovered:
            print(f"           - {r['mission_id']} ({r['name']}): {r['reason']}", flush=True)
    except Exception as e:
        print(f"[startup] Mission recovery failed: {e}", flush=True)

    # Launch the simulation tick loop
    task = asyncio.create_task(simulation_manager.start_loop(tick_interval=0.1))
    try:
        yield
    finally:
        # Shutdown — persist final state before stopping
        simulation_manager.stop()
        task.cancel()
        await mavlink_service.shutdown()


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
    version="0.1.0",
    debug=settings.DEBUG,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router, tags=["Health"])
app.include_router(missions.router, tags=["Missions"])
app.include_router(sandbox.router, tags=["Sandbox"])
app.include_router(agent.router, tags=["Agent"])
app.include_router(auth.router, tags=["Authentication"])
app.include_router(approval.router, tags=["Approval"])
app.include_router(simulation.router, tags=["Simulation"])
app.include_router(missions_new.router, tags=["Missions-v2"])
app.include_router(audit.router, tags=["Audit"])


@app.get("/")
async def root():
    return {"message": f"{settings.APP_NAME} API", "status": "operational"}
