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

# Agent imports
from backend.database import SessionLocal
from backend.models import User
from backend.routes.auth import get_password_hash
from src.agent.agent import Agent

def get_or_create_user(username: str, role: str = "operator"):
    db = SessionLocal()
    user = db.query(User).filter(User.username == username).first()
    if not user:
        # Create user with a default password (for CLI only)
        hashed = get_password_hash("cli123")
        user = User(
            id=str(uuid.uuid4()),
            username=username,
            hashed_password=hashed,
            role=role,
            is_active=1
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    db.close()
    return user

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
    print("\n[INFO] End of validation pipeline. Simulated execution complete (Week 1).")
    sm.transition_to("completed")

def cmd_agent_ask(args):
    db = SessionLocal()
    try:
        username = args.username or "cli_user"
        user = get_or_create_user(username, args.role)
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
        user = get_or_create_user("cli_user", "operator")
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
        # Use admin role to allow discovery
        user = get_or_create_user("cli_admin", "admin")
        agent = Agent(db=db, current_user=user)
        schema = json.loads(args.schema) if args.schema else {}
        result = agent.discover_tool(
            name=args.name,
            description=args.description,
            language=args.language,
            parameters_schema=schema,
            code_template=args.code_template or ""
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
        user = get_or_create_user("cli_admin", "admin")
        agent = Agent(db=db, current_user=user)
        result = agent.delete_tool(args.name)
        print(json.dumps(result, indent=2))
    except Exception as e:
        print(f"[ERROR] {str(e)}")
        sys.exit(1)
    finally:
        db.close()

def main():
    parser = argparse.ArgumentParser(description="ZukoIntel Mission Control CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Validate mission
    v = subparsers.add_parser("validate", help="Validate a mission JSON file")
    v.add_argument("mission_file")
    v.set_defaults(func=cmd_validate)

    # Agent commands
    a = subparsers.add_parser("agent", help="Agent commands")
    a_sub = a.add_subparsers(dest="agent_command", required=True)

    ask_parser = a_sub.add_parser("ask", help="Ask the agent to perform a task")
    ask_parser.add_argument("prompt", help="Natural language prompt")
    ask_parser.add_argument("--role", default="operator", help="User role")
    ask_parser.add_argument("--username", help="Username (will be created if not exists)")
    ask_parser.add_argument("--no-wait", action="store_true", help="Do not wait for approval (execute immediately if permitted)")
    ask_parser.set_defaults(func=cmd_agent_ask)

    list_parser = a_sub.add_parser("list", help="List available tools")
    list_parser.set_defaults(func=cmd_tool_list)

    discover_parser = a_sub.add_parser("discover", help="Register a new tool")
    discover_parser.add_argument("--name", required=True, help="Tool name")
    discover_parser.add_argument("--description", required=True, help="Tool description")
    discover_parser.add_argument("--language", default="python", help="python or bash")
    discover_parser.add_argument("--schema", help="JSON schema for parameters (string)")
    discover_parser.add_argument("--code_template", help="Code template with {params} placeholder")
    discover_parser.set_defaults(func=cmd_tool_discover)

    delete_parser = a_sub.add_parser("delete", help="Delete a tool")
    delete_parser.add_argument("--name", required=True, help="Tool name")
    delete_parser.set_defaults(func=cmd_tool_delete)

    args = parser.parse_args()
    args.func(args)

if __name__ == "__main__":
    main()