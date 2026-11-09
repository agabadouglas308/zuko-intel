#!/usr/bin/env python3
import sys
import os
import argparse
import json
import uuid
from typing import Optional

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../..')))

from src.mce.core.mission import Mission
from src.mce.core.state_machine import StateMachine
from src.mce.htn.planner import HTNPlanner
from src.mce.pcs.solver import PredictiveConstraintSolver
from src.governance.audit_logger import Authorizer, AuditLogger

from backend.database import SessionLocal
from backend.models import User
from backend.routes.auth import get_password_hash
from src.agent.agent import Agent

import httpx

API_BASE = os.getenv("ZUKO_API", "http://localhost:8001")
DEFAULT_USER = os.getenv("ZUKO_USER", "admin")
DEFAULT_PASS = os.getenv("ZUKO_PASS", "admin123")


# ---------------------------------------------------------------------------
# Auth helper — logs in and returns a JWT token
# ---------------------------------------------------------------------------
def _login(username: str = DEFAULT_USER, password: str = DEFAULT_PASS) -> str:
    with httpx.Client(timeout=10.0) as client:
        r = client.post(
            f"{API_BASE}/auth/login",
            data={"username": username, "password": password},
        )
        if r.status_code != 200:
            raise RuntimeError(f"Login failed: {r.status_code} {r.text}")
        return r.json()["access_token"]


def _auth_headers(token: Optional[str] = None):
    if not token:
        token = _login()
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# Legacy mission validation (Stage 0)
# ---------------------------------------------------------------------------
def cmd_validate(args):
    path = args.mission_file
    if not os.path.exists(path):
        print(f"[ERROR] Mission file not found: {path}")
        sys.exit(1)
    print(f"[SITREP] Loading mission from {path}...")
    mission = Mission.from_json(path)
    print(f"[SITREP] Mission {mission.name} (ID: {mission.mission_id}) loaded.")

    sm = StateMachine()
    sm.transition_to("planning")

    planner = HTNPlanner()
    tasks = planner.decompose(mission)
    for i, t in enumerate(tasks):
        print(f"  Task {i+1}: {t['description']}")

    solver = PredictiveConstraintSolver()
    if not solver.validate(mission):
        sm.transition_to("failed")
        print("[STATUS] MISSION INVALID. Aborting.")
        AuditLogger.log("MISSION_VALIDATION_FAILED", {"mission_id": mission.mission_id, "violations": solver.get_violations()})
        sys.exit(1)

    sm.transition_to("awaiting_approval")
    if not Authorizer.require_approval(mission):
        sm.transition_to("aborted")
        print("[STATUS] Mission aborted by operator.")
        sys.exit(0)

    sm.transition_to("approved")
    print("[STATUS] Mission certified and approved. Ready for execution.")
    AuditLogger.log("MISSION_READY_FOR_EXECUTION", {"mission_id": mission.mission_id})
    print("\n[INFO] End of validation pipeline.")
    sm.transition_to("completed")


# ---------------------------------------------------------------------------
# Agent commands (Stage 2)
# ---------------------------------------------------------------------------
def cmd_agent_ask(args):
    db = SessionLocal()
    try:
        username = args.username or "cli_user"
        user = db.query(User).filter(User.username == username).first()
        if not user:
            hashed = get_password_hash("cli123")
            user = User(id=str(uuid.uuid4()), username=username,
                        hashed_password=hashed, role=args.role, is_active=1)
            db.add(user)
            db.commit()
            db.refresh(user)
        agent = Agent(db=db, current_user=user)
        result = agent.ask(args.prompt, wait_for_approval=not args.no_wait)
        print(json.dumps(result, indent=2))
    except Exception as e:
        print(f"[ERROR] {str(e)}")
        sys.exit(1)
    finally:
        db.close()


def cmd_tool_list(args):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == "cli_user").first()
        if not user:
            hashed = get_password_hash("cli123")
            user = User(id=str(uuid.uuid4()), username="cli_user",
                        hashed_password=hashed, role="operator", is_active=1)
            db.add(user)
            db.commit()
            db.refresh(user)
        agent = Agent(db=db, current_user=user)
        tools = agent.list_tools()
        print("Tools:")
        for t in tools:
            print(f"  {t['name']}: {t['description']} (lang: {t['language']})")
    except Exception as e:
        print(f"[ERROR] {str(e)}")
        sys.exit(1)
    finally:
        db.close()


def cmd_tool_discover(args):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == "cli_admin").first()
        if not user:
            hashed = get_password_hash("cli123")
            user = User(id=str(uuid.uuid4()), username="cli_admin",
                        hashed_password=hashed, role="admin", is_active=1)
            db.add(user)
            db.commit()
            db.refresh(user)
        agent = Agent(db=db, current_user=user)
        schema = json.loads(args.schema) if args.schema else {}
        result = agent.discover_tool(
            name=args.name,
            description=args.description,
            language=args.language,
            parameters_schema=schema,
            code_template=args.code_template or "",
        )
        print(json.dumps(result, indent=2))
    except Exception as e:
        print(f"[ERROR] {str(e)}")
        sys.exit(1)
    finally:
        db.close()


def cmd_tool_delete(args):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == "cli_admin").first()
        if not user:
            print("[ERROR] No cli_admin user found.")
            sys.exit(1)
        agent = Agent(db=db, current_user=user)
        result = agent.delete_tool(args.name)
        print(json.dumps(result, indent=2))
    except Exception as e:
        print(f"[ERROR] {str(e)}")
        sys.exit(1)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Mission commands (Stage 6)
# ---------------------------------------------------------------------------
def cmd_mission_create(args):
    payload = {
        "name": args.name,
        "objective": args.objective,
        "use_llm": not args.no_llm,
    }
    if args.type:
        payload["mission_type"] = args.type
    if args.vehicle_id:
        payload["vehicle_id"] = args.vehicle_id
    if args.parameters:
        payload["parameters"] = json.loads(args.parameters)

    with httpx.Client(timeout=30.0) as client:
        r = client.post(f"{API_BASE}/missions", json=payload, headers=_auth_headers(args.token))
        if r.status_code != 200:
            print(f"[ERROR] {r.status_code}: {r.text}")
            sys.exit(1)
        print(json.dumps(r.json(), indent=2))


def cmd_mission_list(args):
    with httpx.Client(timeout=10.0) as client:
        r = client.get(f"{API_BASE}/missions", headers=_auth_headers(args.token))
        print(json.dumps(r.json(), indent=2))


def cmd_mission_status(args):
    with httpx.Client(timeout=10.0) as client:
        r = client.get(f"{API_BASE}/missions/{args.mission_id}", headers=_auth_headers(args.token))
        if r.status_code != 200:
            print(f"[ERROR] {r.status_code}: {r.text}")
            sys.exit(1)
        print(json.dumps(r.json(), indent=2))


def cmd_mission_events(args):
    with httpx.Client(timeout=10.0) as client:
        r = client.get(f"{API_BASE}/missions/{args.mission_id}/events", headers=_auth_headers(args.token))
        if r.status_code != 200:
            print(f"[ERROR] {r.status_code}: {r.text}")
            sys.exit(1)
        events = r.json()
        for e in events:
            ts = e.get("timestamp", "")[:19]
            print(f"[{ts}] {e['event_type']:24s} actor={e.get('actor')} details={json.dumps(e.get('details', {}))[:120]}")


def cmd_mission_watch(args):
    """
    Live stream of mission events via WebSocket.
    """
    import asyncio
    import websockets

    token = args.token or _login()
    ws_url = API_BASE.replace("http://", "ws://").replace("https://", "wss://")
    url = f"{ws_url}/missions/{args.mission_id}/ws?token={token}"

    async def _run():
        try:
            async with websockets.connect(url) as ws:
                print(f"[WATCH] Connected to mission {args.mission_id}")
                async for message in ws:
                    try:
                        evt = json.loads(message)
                        ts = evt.get("timestamp", "")[:19]
                        print(f"[{ts}] {evt['event_type']:24s} {json.dumps(evt.get('details', {}))[:100]}")
                    except Exception:
                        print(message)
        except Exception as e:
            print(f"[ERROR] WebSocket error: {e}")

    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        print("\n[WATCH] Stopped by user")


def cmd_mission_approve(args):
    with httpx.Client(timeout=10.0) as client:
        r = client.post(f"{API_BASE}/missions/{args.mission_id}/approve", headers=_auth_headers(args.token))
        if r.status_code != 200:
            print(f"[ERROR] {r.status_code}: {r.text}")
            sys.exit(1)
        print(json.dumps(r.json(), indent=2))


def cmd_mission_execute(args):
    token = args.token or _login()
    with httpx.Client(timeout=10.0) as client:
        r = client.post(
            f"{API_BASE}/missions/{args.mission_id}/execute-with-token",
            json={"token": token},
            headers={"Authorization": f"Bearer {token}"},
        )
        if r.status_code != 200:
            print(f"[ERROR] {r.status_code}: {r.text}")
            sys.exit(1)
        print(json.dumps(r.json(), indent=2))


def cmd_mission_pause(args):
    with httpx.Client(timeout=10.0) as client:
        r = client.post(f"{API_BASE}/missions/{args.mission_id}/pause", headers=_auth_headers(args.token))
        print(json.dumps(r.json(), indent=2))


def cmd_mission_resume(args):
    with httpx.Client(timeout=10.0) as client:
        r = client.post(f"{API_BASE}/missions/{args.mission_id}/resume", headers=_auth_headers(args.token))
        print(json.dumps(r.json(), indent=2))


def cmd_mission_abort(args):
    with httpx.Client(timeout=10.0) as client:
        r = client.post(f"{API_BASE}/missions/{args.mission_id}/abort", headers=_auth_headers(args.token))
        print(json.dumps(r.json(), indent=2))


# ---------------------------------------------------------------------------
# Main parser
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="ZukoIntel Mission Control CLI")
    parser.add_argument("--token", help="JWT token (skip auto-login)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # ---- validate (Stage 0) ----
    v = subparsers.add_parser("validate", help="Validate a legacy mission JSON file")
    v.add_argument("mission_file")
    v.set_defaults(func=cmd_validate)

    # ---- agent (Stage 2) ----
    a = subparsers.add_parser("agent", help="Agent commands")
    a_sub = a.add_subparsers(dest="agent_command", required=True)

    ask_parser = a_sub.add_parser("ask", help="Ask the agent to perform a task")
    ask_parser.add_argument("prompt")
    ask_parser.add_argument("--role", default="operator")
    ask_parser.add_argument("--username")
    ask_parser.add_argument("--no-wait", action="store_true")
    ask_parser.set_defaults(func=cmd_agent_ask)

    list_parser = a_sub.add_parser("list", help="List available tools")
    list_parser.set_defaults(func=cmd_tool_list)

    disc_parser = a_sub.add_parser("discover", help="Register a new tool")
    disc_parser.add_argument("--name", required=True)
    disc_parser.add_argument("--description", required=True)
    disc_parser.add_argument("--language", default="python")
    disc_parser.add_argument("--schema")
    disc_parser.add_argument("--code_template")
    disc_parser.set_defaults(func=cmd_tool_discover)

    del_parser = a_sub.add_parser("delete", help="Delete a tool")
    del_parser.add_argument("--name", required=True)
    del_parser.set_defaults(func=cmd_tool_delete)

    # ---- mission (Stage 6) ----
    m = subparsers.add_parser("mission", help="Mission commands")
    m_sub = m.add_subparsers(dest="mission_command", required=True)

    mc = m_sub.add_parser("create", help="Create a mission")
    mc.add_argument("--name", required=True)
    mc.add_argument("--objective", required=True)
    mc.add_argument(
        "--type",
        choices=[
            "inspect", "patrol", "search", "deliver",
            "perimeter", "grid_scan", "waypoint_list", "survey",
            "response", "custom",
        ],
        help="Mission template. Omit to let the LLM advisor infer it.",
    )
    mc.add_argument("--vehicle-id")
    mc.add_argument("--parameters", help="JSON string of parameters")
    mc.add_argument("--no-llm", action="store_true")
    mc.set_defaults(func=cmd_mission_create)

    ml = m_sub.add_parser("list", help="List missions")
    ml.set_defaults(func=cmd_mission_list)

    ms = m_sub.add_parser("status", help="Get mission status")
    ms.add_argument("mission_id")
    ms.set_defaults(func=cmd_mission_status)

    me = m_sub.add_parser("events", help="Get mission events")
    me.add_argument("mission_id")
    me.set_defaults(func=cmd_mission_events)

    mw = m_sub.add_parser("watch", help="Live stream mission events (WebSocket)")
    mw.add_argument("mission_id")
    mw.set_defaults(func=cmd_mission_watch)

    ma = m_sub.add_parser("approve", help="Approve mission")
    ma.add_argument("mission_id")
    ma.set_defaults(func=cmd_mission_approve)

    mx = m_sub.add_parser("execute", help="Execute approved mission")
    mx.add_argument("mission_id")
    mx.set_defaults(func=cmd_mission_execute)

    mp = m_sub.add_parser("pause", help="Pause mission")
    mp.add_argument("mission_id")
    mp.set_defaults(func=cmd_mission_pause)

    mr = m_sub.add_parser("resume", help="Resume mission")
    mr.add_argument("mission_id")
    mr.set_defaults(func=cmd_mission_resume)

    mb = m_sub.add_parser("abort", help="Abort mission")
    mb.add_argument("mission_id")
    mb.set_defaults(func=cmd_mission_abort)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
