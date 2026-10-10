#!/usr/bin/env python3
"""
Run a fleet scenario against a running backend.

    python scripts/run_scenario.py patrol
    python scripts/run_scenario.py search_and_contain
    python scripts/run_scenario.py relay_chain

What it does:
  1. Registers the scenario's Fleet in the in-process fleet registry.
  2. Creates the required vehicles via POST /sim/vehicles.
  3. Creates the mission via POST /missions.
  4. Approves and executes the mission.
  5. Prints the timeline until completion.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import httpx

from src.fleet import fleet_registry
from src.fleet import scenarios as scenario_lib


API_BASE = os.getenv("ZUKO_API", "http://localhost:8001")
DEFAULT_USER = os.getenv("ZUKO_USER", "admin")
DEFAULT_PASS = os.getenv("ZUKO_PASS", "admin123")


def login() -> str:
    r = httpx.post(
        f"{API_BASE}/auth/login",
        data={"username": DEFAULT_USER, "password": DEFAULT_PASS},
        timeout=10.0,
    )
    if r.status_code != 200:
        sys.exit(f"Login failed: {r.status_code} {r.text}")
    return r.json()["access_token"]


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def ensure_vehicle(client: httpx.Client, token: str, vid: str) -> str:
    """Create a vehicle with a specific ID is not possible via the API.
    We create one and rename our fleet member to match its server-side id."""
    r = client.post(
        f"{API_BASE}/sim/vehicles",
        json={"name": vid},
        headers=auth(token),
    )
    if r.status_code != 200:
        sys.exit(f"Vehicle create failed: {r.status_code} {r.text}")
    return r.json()["vehicle_id"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", choices=scenario_lib.list_scenarios())
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--poll", type=float, default=2.0)
    args = ap.parse_args()

    scenario = scenario_lib.load(args.scenario)
    fleet = scenario["fleet"]
    mission_spec = scenario["mission"]

    print(f"[run] Scenario: {scenario['name']}")
    print(f"[run] Notes:    {scenario['notes']}")

    token = login()

    with httpx.Client(timeout=30.0) as client:
        # Create one vehicle per fleet member, capture server-side IDs
        vid_map = {}
        for member in fleet.members:
            server_id = ensure_vehicle(client, token, member.vehicle_id)
            vid_map[member.vehicle_id] = server_id
            print(f"[run]   {member.vehicle_id:20s} -> {server_id}")

        # Rewrite the fleet with server-side IDs
        for member in fleet.members:
            member.vehicle_id = vid_map[member.vehicle_id]

        # Register the fleet via the API so the BACKEND's in-memory
        # registry holds it. Calling fleet_registry.register() here
        # would only modify this script's process, which exits.
        r = client.post(
            f"{API_BASE}/fleet",
            json=fleet.to_dict(),
            headers=auth(token),
        )
        if r.status_code != 200:
            sys.exit(f"Fleet register failed: {r.status_code} {r.text}")
        print(f"[run] Fleet registered via API: {fleet.id} ({fleet.name})")

        # Rewrite the mission's vehicle_ids with server-side IDs
        mission_spec = dict(mission_spec)
        mission_spec["vehicle_ids"] = [
            vid_map.get(v, v) for v in mission_spec["vehicle_ids"]
        ]

        # Create the mission
        payload = {
            "name": mission_spec["name"],
            "objective": f"Scenario run: {scenario['name']}",
            "mission_type": mission_spec["mission_type"],
            "parameters": mission_spec["parameters"],
            "vehicle_ids": mission_spec["vehicle_ids"],
            "use_llm": False,
        }
        r = client.post(
            f"{API_BASE}/missions",
            json=payload,
            headers=auth(token),
        )
        if r.status_code != 200:
            sys.exit(f"Mission create failed: {r.status_code} {r.text}")
        mission = r.json()
        mid = mission["id"]
        print(f"[run] Mission created: {mid} (state={mission['state']})")

        # Approve
        r = client.post(
            f"{API_BASE}/missions/{mid}/approve",
            headers=auth(token),
        )
        if r.status_code != 200:
            sys.exit(f"Approve failed: {r.status_code} {r.text}")
        print(f"[run] Mission approved")

        # Execute
        r = client.post(
            f"{API_BASE}/missions/{mid}/execute-with-token",
            json={"token": token},
            headers=auth(token),
        )
        if r.status_code != 200:
            sys.exit(f"Execute failed: {r.status_code} {r.text}")
        print(f"[run] Mission executing…")

        # Poll for completion
        started = time.time()
        while time.time() - started < args.timeout:
            time.sleep(args.poll)
            r = client.get(f"{API_BASE}/missions/{mid}", headers=auth(token))
            if r.status_code != 200:
                continue
            state = r.json()["state"]
            print(f"[run]   state={state}")
            if state in ("completed", "failed", "aborted"):
                break

        # Print the event timeline
        r = client.get(f"{API_BASE}/missions/{mid}/events", headers=auth(token))
        events = r.json() if r.status_code == 200 else []
        print()
        print(f"[run] Timeline ({len(events)} events):")
        for e in events:
            ts = (e.get("timestamp") or "")[:19]
            print(f"  {ts}  {e.get('event_type'):28s}  {(e.get('details') or {})}")


if __name__ == "__main__":
    main()
