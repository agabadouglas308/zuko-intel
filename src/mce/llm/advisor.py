"""
Mission Intelligence Advisor (GROQ).

Two responsibilities:
  1. Parse a natural-language objective into a structured mission request.
  2. Given a set of constraint violations, suggest mitigations in plain English.

The advisor NEVER executes actions. It only returns structured data
to the deterministic planner, which remains the sole source of truth.
"""
from dotenv import load_dotenv
load_dotenv()
import os
import json
from typing import Dict, Any, List, Optional
from groq import Groq


class MissionAdvisor:
    def __init__(self):
        from src.system.airgap import airgap
        self._airgap = airgap
        self.client = Groq(api_key=os.getenv("GROQ_API_KEY"))
        self.model = os.getenv("GROQ_MODEL", "mixtral-8x7b-32768")

    def is_available(self) -> bool:
        """LLM is unavailable in air-gap mode — no external calls permitted."""
        return not self._airgap.enabled

    # ------------------------------------------------------------------
    # 1. Natural language -> structured mission request
    # ------------------------------------------------------------------
    def interpret_objective(self, objective: str, defaults: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Turn an operator's free-text objective into a mission request.

        Returns:
            {
              "mission_type": "inspect" | "patrol" | "search" | "deliver" | "custom",
              "parameters": {...},
              "reasoning": str,
              "confidence": float,
            }
        """
        if self._airgap.enabled:
            self._airgap.record_block("llm_advisor")
            return {
                "mission_type": "custom",
                "parameters": {},
                "reasoning": "air-gap: LLM interpretation disabled; falling back to custom mission type",
                "confidence": 0.0,
            }

        defaults = defaults or {}

        system_prompt = """
You are ZukoIntel's mission planning assistant.

You translate an operator's objective into a structured mission request.

Supported mission types and their parameter schemas:

- "inspect": fly to a target, descend, hover, return.
    parameters: {
      "target": {"x": float, "y": float, "z": float},
      "cruise_alt": float (default 20),
      "inspect_alt": float (default 8),
      "hover_seconds": int (default 10)
    }

- "patrol": loop through a list of waypoints.
    parameters: {
      "waypoints": [{"x": float, "y": float, "z": float}, ...],
      "cruise_alt": float (default 20),
      "loops": int (default 1)
    }

- "search": lawnmower grid search over a rectangular area.
    parameters: {
      "center": {"x": float, "y": float},
      "width": float,
      "height": float,
      "spacing": float (default 20),
      "cruise_alt": float (default 25)
    }

- "deliver": pickup, hover, fly to dropoff, hover, return.
    parameters: {
      "pickup": {"x": float, "y": float, "z": float},
      "dropoff": {"x": float, "y": float, "z": float},
      "cruise_alt": float (default 20),
      "hover_seconds": int (default 5)
    }

- "perimeter": sweep a polygon boundary, then return.
    parameters: {
      "polygon": [{"x": float, "y": float, "z": float}, ...],
      "cruise_alt": float (default 25),
      "loops": int (default 1),
      "close_loop": bool (default true)
    }

- "grid_scan": dense lawnmower sweep with configurable overlap.
    parameters: {
      "center": {"x": float, "y": float},
      "width": float,
      "height": float,
      "spacing": float (default 15),
      "overlap_pct": float (default 20),
      "cruise_alt": float (default 30),
      "sweep_axis": "x" | "y" (default "x")
    }

- "waypoint_list": fly through operator-supplied waypoints in order.
    parameters: {
      "waypoints": [{"x": float, "y": float, "z": float}, ...],
      "cruise_alt": float (default 20)
    }

- "survey": grid with a descend-and-hover at each grid point.
    parameters: {
      "center": {"x": float, "y": float},
      "width": float,
      "height": float,
      "spacing": float (default 20),
      "cruise_alt": float (default 30),
      "capture_alt": float (default 15),
      "hover_seconds": int (default 3)
    }

- "response": governed reaction to a perception event (used by the
  reactive pipeline; usually not chosen by the operator directly).
    parameters: {
      "target": {"x": float, "y": float, "z": float},
      "standoff_m": float (default 30),
      "loiter_seconds": int (default 20),
      "cruise_alt": float (default 25),
      "approach_heading_deg": float (default 0)
    }

- "custom": fallback. Only use if none of the above fit.

If the objective lacks specific coordinates, invent reasonable ones
between -100 and 100 meters, but say so in the reasoning field.

Return a JSON object with:
{
  "mission_type": "<type>",
  "parameters": {...},
  "reasoning": "<short explanation>",
  "confidence": <0.0-1.0>
}
"""

        user_prompt = f"Operator objective: {objective}\nDefaults: {json.dumps(defaults)}"

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.1,
                response_format={"type": "json_object"},
            )
            data = json.loads(response.choices[0].message.content)
        except Exception as e:
            return {
                "mission_type": "custom",
                "parameters": {},
                "reasoning": f"LLM error: {e}",
                "confidence": 0.0,
            }

        return data

    # ------------------------------------------------------------------
    # 2. Violation -> mitigation suggestion
    # ------------------------------------------------------------------
    def suggest_mitigations(self, violations: List[str], context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Given constraint violations, propose mitigations.

        Returns:
            {
              "summary": str,
              "options": [
                 {"action": "abort" | "modify_plan" | "retry" | "loiter",
                  "description": str,
                  "changes": {...}   # optional, structured modifications
                 }
              ]
            }
        """
        if not violations:
            return {"summary": "No violations.", "options": []}

        if self._airgap.enabled:
            self._airgap.record_block("llm_advisor")
            return {
                "summary": "air-gap: LLM mitigation suggestions disabled",
                "options": [],
            }

        system_prompt = """
You are ZukoIntel's mission recovery advisor.

You are given a list of constraint violations from a Predictive Constraint Solver
and a snapshot of the mission context. Propose 2-3 mitigation options.

Each option must use one of these actions:
  - "abort"        : end mission and land immediately
  - "modify_plan"  : change waypoints or parameters
  - "retry"        : attempt the same action again
  - "loiter"       : hover in place and wait

Return a JSON object:
{
  "summary": "<one sentence describing the issue>",
  "options": [
    {"action": "...", "description": "...", "changes": {...}}
  ]
}
"""

        user_prompt = (
            f"Violations:\n" + "\n".join(f"- {v}" for v in violations) +
            f"\n\nContext:\n{json.dumps(context, indent=2)}"
        )

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.2,
                response_format={"type": "json_object"},
            )
            return json.loads(response.choices[0].message.content)
        except Exception as e:
            return {"summary": f"Advisor error: {e}", "options": []}
