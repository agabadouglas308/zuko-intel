"""
Regression guard for API routing through the dev and production proxies.

Two real deployment bugs existed before this test:

  * Vite only proxied a handful of prefixes, so pages calling
    /perception, /policy, /fleet, /tracks, /decision-audit, /reactive or
    /i18n received the SPA fallback instead of JSON under `npm run dev`.
  * Both nginx configs omitted /policy and /effector, so Policy pages
    received index.html in the Docker/bare-metal deployment.

The test derives the prefix list from the FastAPI routers themselves, so
adding a route without updating the proxies fails CI.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROUTE_DECORATOR = re.compile(
    r"@router\.(?:get|post|put|patch|delete|websocket)\(\s*[\"']([^\"']+)"
)


def _backend_prefixes() -> set[str]:
    prefixes = set()
    for path in sorted((ROOT / "backend" / "routes").glob("*.py")):
        for match in ROUTE_DECORATOR.finditer(path.read_text()):
            route = match.group(1).strip("/")
            if route:
                prefixes.add(route.split("/", 1)[0])
    return prefixes


def _nginx_prefixes(path: Path) -> set[str]:
    text = path.read_text()
    marker = "location ~ ^/("
    line = next(
        (ln for ln in text.splitlines() if marker in ln),
        None,
    )
    assert line is not None, f"no API location block in {path}"
    inner = line.split(marker, 1)[1].split(")(/|$)", 1)[0]
    return set(inner.split("|"))


def _vite_prefixes(path: Path) -> set[str]:
    text = path.read_text()
    block = text.split("const API_PREFIXES = [", 1)[1].split("]", 1)[0]
    # Support both "'/auth'" and "'auth'" list styles.
    return {
        m.group(1)
        for m in re.finditer(r"['\"]/?([a-z][a-z0-9-]*)['\"]", block)
    }


def test_every_backend_prefix_is_proxied_in_vite():
    backend = _backend_prefixes()
    for name in ("vite.config.ts", "frontend/vite.config.ts"):
        missing = backend - _vite_prefixes(ROOT / name)
        assert not missing, f"{name} is missing proxy entries for: {sorted(missing)}"


def test_every_backend_prefix_is_proxied_in_nginx():
    backend = _backend_prefixes()
    for name in ("nginx.conf", "nginx-baremetal.conf"):
        missing = backend - _nginx_prefixes(ROOT / "deploy" / name)
        assert not missing, f"deploy/{name} is missing proxy entries for: {sorted(missing)}"


def test_known_policy_and_perception_prefixes_are_present():
    """Pin the two regressions specifically, independent of parser changes."""
    for proxies in (
        _vite_prefixes(ROOT / "vite.config.ts"),
        _vite_prefixes(ROOT / "frontend" / "vite.config.ts"),
        _nginx_prefixes(ROOT / "deploy" / "nginx.conf"),
        _nginx_prefixes(ROOT / "deploy" / "nginx-baremetal.conf"),
    ):
        assert "policy" in proxies
        assert "perception" in proxies
        assert "effector" in proxies
