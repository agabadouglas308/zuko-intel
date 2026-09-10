import os

base = "."
dirs = [
    "docker",
    "logs",
    "missions",
    "src/mce/core",
    "src/mce/htn",
    "src/mce/pcs",
    "src/mce/cli",
    "src/governance",
    "src/llm_bridge",
    "src/ros2_bridge",
    "src/simulation/worlds"
]
for d in dirs:
    os.makedirs(os.path.join(base, d), exist_ok=True)

files = {
    "docker/Dockerfile": """FROM ros:humble-ros-base-jammy
RUN apt-get update && apt-get install -y python3-pip python3-venv python3-dev build-essential && rm -rf /var/lib/apt/lists/*
RUN pip3 install --upgrade pip && pip3 install casadi pyhop numpy
WORKDIR /workspace
CMD ["/bin/bash"]""",
    "docker/docker-compose.yml": """version: '3.8'
services:
  zuko-dev:
    build: .
    container_name: zuko_intel_hq
    volumes:
      - ../src:/workspace/src
      - ../missions:/workspace/missions
      - ../logs:/workspace/logs
    working_dir: /workspace
    stdin_open: true
    tty: true
    command: ["/bin/bash"]
    network_mode: host""",
    "src/mce/core/state_machine.py": """from enum import Enum

class MissionState(Enum):
    IDLE = "idle"
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    EXECUTING = "executing"
    PAUSED = "paused"
    COMPLETED = "completed"
    ABORTED = "aborted"
    FAILED = "failed"

class StateMachine:
    def __init__(self):
        self.state = MissionState.IDLE
    def transition_to(self, new_state):
        print(f"[STATE] Transitioning: {self.state.value} -> {new_state.value}")
        self.state = new_state
        return True
    def is_executable(self):
        return self.state in [MissionState.APPROVED, MissionState.EXECUTING]""",
    "src/mce/core/mission.py": """from dataclasses import dataclass, field
from typing import List
import uuid, json

@dataclass
class Waypoint:
    x: float
    y: float
    z: float
    tolerance: float = 2.0

@dataclass
class Mission:
    mission_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = "Unnamed Mission"
    waypoints: List[Waypoint] = field(default_factory=list)
    battery_capacity: float = 100.0
    max_altitude: float = 120.0

    @classmethod
    def from_json(cls, path):
        with open(path) as f:
            data = json.load(f)
        return cls(
            name=data.get('name', 'Unnamed'),
            waypoints=[Waypoint(**wp) for wp in data.get('waypoints', [])],
            battery_capacity=data.get('battery_capacity', 100.0),
            max_altitude=data.get('max_altitude', 120.0)
        )
    def to_dict(self):
        return {
            "mission_id": self.mission_id,
            "name": self.name,
            "waypoints": [{"x": w.x, "y": w.y, "z": w.z, "tolerance": w.tolerance} for w in self.waypoints],
            "battery_capacity": self.battery_capacity,
            "max_altitude": self.max_altitude
        }""",
    "src/mce/htn/planner.py": """from src.mce.core.mission import Mission

class HTNPlanner:
    def __init__(self):
        self.task_graph = []
    def decompose(self, mission: Mission):
        print("[HTN] Decomposing mission...")
        self.task_graph = []
        if mission.waypoints and mission.waypoints[0].z > 0:
            self.task_graph.append({
                "type": "takeoff",
                "altitude": mission.waypoints[0].z,
                "description": f"Climb to {mission.waypoints[0].z}m AGL"
            })
        for idx, wp in enumerate(mission.waypoints):
            self.task_graph.append({
                "type": "navigate",
                "waypoint": f"WP_{idx+1}",
                "x": wp.x,
                "y": wp.y,
                "z": wp.z,
                "description": f"Navigate to WP_{idx+1} ({wp.x}, {wp.y})"
            })
        if mission.waypoints:
            last = mission.waypoints[-1]
            if last.z > 0:
                self.task_graph.append({"type": "land", "description": f"Landing from {last.z}m"})
            else:
                self.task_graph.append({"type": "land", "description": "Landing at current position"})
        print(f"[HTN] Decomposed into {len(self.task_graph)} primitive tasks.")
        return self.task_graph
    def get_plan_summary(self):
        return self.task_graph""",
    "src/mce/pcs/solver.py": """import math
from src.mce.core.mission import Mission
from src.mce.htn.planner import HTNPlanner

class PredictiveConstraintSolver:
    def __init__(self):
        self.violations = []
    def validate(self, mission: Mission):
        print("[PCS] Running constraint validation...")
        self.violations = []
        planner = HTNPlanner()
        planner.decompose(mission)

        for wp in mission.waypoints:
            if wp.z > mission.max_altitude:
                self.violations.append(f"Waypoint altitude {wp.z}m exceeds max {mission.max_altitude}m")

        total = 0.0
        prev = None
        for wp in mission.waypoints:
            if prev:
                total += math.sqrt((wp.x - prev.x)**2 + (wp.y - prev.y)**2 + (wp.z - prev.z)**2)
            prev = wp
        total += 20.0
        energy = total * 0.5
        margin = mission.battery_capacity - energy

        if margin < 0:
            self.violations.append(f"Battery depletion: Need {energy:.1f}Wh, have {mission.battery_capacity}Wh")
        else:
            print(f"[PCS] Battery margin: {margin:.1f}Wh ({margin/mission.battery_capacity*100:.0f}%)")

        for wp in mission.waypoints:
            if abs(wp.x) > 500 or abs(wp.y) > 500:
                self.violations.append(f"Waypoint ({wp.x}, {wp.y}) outside geofence (plus or minus 500m)")

        if self.violations:
            print("[PCS] FAIL: Violation detected.")
            for v in self.violations:
                print(f"  - {v}")
            return False
        else:
            print("[PCS] PASS: Mission certified.")
            return True
    def get_violations(self):
        return self.violations""",
    "src/governance/audit_logger.py": """import json
import datetime
import os

LOG_FILE = "/workspace/logs/audit.jsonl"

class AuditLogger:
    @staticmethod
    def log(action: str, details: dict):
        entry = {
            "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
            "action": action,
            "details": details
        }
        os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
        with open(LOG_FILE, 'a') as f:
            f.write(json.dumps(entry) + "\\n")
        print(f"[AUDIT] {action} logged.")

class Authorizer:
    @staticmethod
    def require_approval(mission):
        print(f"[GOV] Mission {mission.mission_id} requires operator approval.")
        print(f"      Details: {mission.to_dict()}")
        resp = input("[GOV] Approve mission? (Y/N): ").strip().upper()
        if resp == 'Y':
            AuditLogger.log("MISSION_APPROVED", {"mission_id": mission.mission_id})
            return True
        else:
            AuditLogger.log("MISSION_REJECTED", {"mission_id": mission.mission_id})
            return False""",
    "src/llm_bridge/advisor.py": """def suggest_mission_name(prompt: str) -> str:
    return f\"Mission based on: {prompt[:30]}...\"""",
    "src/mce/cli/zukoctl.py": """#!/usr/bin/env python3
import sys
import os
import argparse

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../..')))

from src.mce.core.mission import Mission
from src.mce.core.state_machine import StateMachine
from src.mce.htn.planner import HTNPlanner
from src.mce.pcs.solver import PredictiveConstraintSolver
from src.governance.audit_logger import Authorizer, AuditLogger

def cmd_validate(args):
    path = args.mission_file
    if not os.path.exists(path):
        print(f"[ERROR] Mission file not found: {path}")
        sys.exit(1)
    print(f"[SITREP] Loading mission from {path}...")
    mission = Mission.from_json(path)
    print(f"[SITREP] Mission \"{mission.name}\" (ID: {mission.mission_id}) loaded.")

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
    print("\\n[INFO] End of validation pipeline. Simulated execution complete (Week 1).")
    sm.transition_to("completed")

def main():
    parser = argparse.ArgumentParser(description="ZukoIntel Mission Control CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    v = subparsers.add_parser("validate", help="Validate a mission JSON file")
    v.add_argument("mission_file")
    v.set_defaults(func=cmd_validate)

    r = subparsers.add_parser("run", help="Run a mission in simulation")
    r.add_argument("mission_file")
    r.set_defaults(func=cmd_validate)

    args = parser.parse_args()
    args.func(args)

if __name__ == "__main__":
    main()""",
    "missions/waypoint_mission_a.json": """{
    "name": "Operation Alpha",
    "waypoints": [
        {"x": 0.0, "y": 0.0, "z": 15.0, "tolerance": 2.0},
        {"x": 100.0, "y": 50.0, "z": 15.0, "tolerance": 2.0},
        {"x": 0.0, "y": 0.0, "z": 0.0, "tolerance": 2.0}
    ],
    "battery_capacity": 100.0,
    "max_altitude": 120.0
}""",
    "README.md": """# ZukoIntel - Autonomous Mission Control Platform
Phase 1 Status: FOB Established. Dev Environment Ready.

Commands:
- Validate a mission: ./src/mce/cli/zukoctl.py validate missions/waypoint_mission_a.json
- Build Docker: cd docker && docker-compose build && docker-compose run zuko-dev

Next Steps: Week 2 - LLM Advisor (GROQ) integration."""
}

for relpath, content in files.items():
    full = os.path.join(base, relpath)
    with open(full, 'w') as f:
        f.write(content)
    if relpath.endswith("zukoctl.py"):
        os.chmod(full, 0o755)

init_dirs = [
    "src/mce", "src/mce/core", "src/mce/htn", "src/mce/pcs", "src/mce/cli",
    "src/governance", "src/llm_bridge", "src/ros2_bridge"
]
for d in init_dirs:
    open(os.path.join(base, d, "__init__.py"), 'a').close()

print("[SUCCESS] Project source files created.")
print("Next: ./src/mce/cli/zukoctl.py validate missions/waypoint_mission_a.json")
