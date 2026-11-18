"""Health endpoint regression tests.

The old implementation checked `if db`, which is always true for a
SQLAlchemy Session, so /health reported "connected" while PostgreSQL was
down. These tests pin the real round-trip and the degraded response.
"""
import json


async def test_health_reports_connected_database(client):
    r = await client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["database"] == "connected"
    assert body["version"]


async def test_health_reports_degraded_when_query_fails():
    from backend.routes.health import health_check

    class BrokenDB:
        def execute(self, *args, **kwargs):
            raise RuntimeError("database is unreachable")

        def rollback(self):
            pass

    response = await health_check(BrokenDB())
    assert response.status_code == 503
    body = json.loads(response.body)
    assert body["status"] == "degraded"
    assert body["database"] == "disconnected"


async def test_health_does_not_leak_exception_text():
    from backend.routes.health import health_check

    class BrokenDB:
        def execute(self, *args, **kwargs):
            raise RuntimeError("postgresql://user:secret@db/internal")

        def rollback(self):
            pass

    response = await health_check(BrokenDB())
    body = json.loads(response.body)
    assert "secret" not in json.dumps(body)
    assert "postgresql" not in json.dumps(body)
