import json
import datetime
import os
from src.util.time import utcnow

# Use a relative path inside the project
LOG_FILE = "logs/audit.jsonl"

class AuditLogger:
    @staticmethod
    def log(action: str, details: dict):
        entry = {
            "timestamp": utcnow().isoformat() + "Z",
            "action": action,
            "details": details
        }
        # Ensure the logs directory exists
        os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
        with open(LOG_FILE, 'a') as f:
            f.write(json.dumps(entry) + "\n")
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
            return False
