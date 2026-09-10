import os
import json
from typing import Dict, Any, List
from groq import Groq
from sqlalchemy.orm import Session

from src.sandbox.manager import SandboxManager
from src.governance.audit_logger import AuditLogger
from backend.models import Tool, ToolPermission, User
from backend.database import SessionLocal
from backend.approval_agent import ApprovalService


class Agent:
    def __init__(self, db: Session = None, current_user: User = None):
        self.db = db or SessionLocal()
        self.current_user = current_user
        self.sandbox = SandboxManager()
        self.client = Groq(api_key=os.getenv("GROQ_API_KEY"))
        self.model = os.getenv("GROQ_MODEL", "mixtral-8x7b-32768")

    def set_current_user(self, user: User):
        self.current_user = user

    def ask(self, prompt: str, user_role: str = "operator",
            wait_for_approval: bool = True) -> Dict[str, Any]:
        if not self.current_user:
            raise RuntimeError("Current user not set.")

        # 1. Fetch available tools
        tools = self.db.query(Tool).filter(Tool.is_active == 1).all()
        if not tools:
            return {"error": "No tools available. Please discover tools first."}

        tool_descriptions = [
            {
                "name": t.name,
                "description": t.description,
                "parameters": t.parameters_schema or {},
            }
            for t in tools
        ]

        # 2. Ask GROQ to pick a tool
        system_prompt = f"""
You are an agent that maps user requests to tool calls.
Available tools:
{json.dumps(tool_descriptions, indent=2)}

Return a JSON object with:
- "tool": the name of the tool to use
- "parameters": a dictionary of parameter values for the tool
- "reasoning": a brief explanation of your choice

If no tool matches, return:
{{
  "tool": "none",
  "parameters": {{}},
  "reasoning": "explanation why no tool fits"
}}
"""
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,
                response_format={"type": "json_object"},
            )
            data = json.loads(response.choices[0].message.content)
        except Exception as e:
            AuditLogger.log("AGENT_GROQ_ERROR", {"error": str(e), "prompt": prompt})
            return {"error": f"LLM error: {str(e)}"}

        tool_name = data.get("tool")
        params = data.get("parameters", {})
        if tool_name == "none":
            return {"error": data.get("reasoning", "No suitable tool found.")}

        # 3. Verify tool exists
        tool_obj = (
            self.db.query(Tool)
            .filter(Tool.name == tool_name, Tool.is_active == 1)
            .first()
        )
        if not tool_obj:
            return {"error": f"Tool '{tool_name}' not found in registry."}

        # 4. Check permissions
        perm = (
            self.db.query(ToolPermission)
            .filter(
                ToolPermission.tool_id == tool_obj.id,
                ToolPermission.role == self.current_user.role,
            )
            .first()
        )
        if not perm or perm.allowed == 0:
            return {
                "error": f"User role '{self.current_user.role}' is not allowed to use '{tool_name}'."
            }

        # 5. Approval gate
        if perm.requires_approval and wait_for_approval:
            approval_service = ApprovalService(self.db, self.current_user)
            request_id = approval_service.create_request(
                action_type="tool_execution",
                action_details={"tool": tool_name, "parameters": params},
            )
            AuditLogger.log(
                "AGENT_APPROVAL_REQUESTED",
                {"request_id": request_id, "tool": tool_name},
            )
            try:
                status = approval_service.wait_for_approval_sync(request_id, timeout=30)
            except TimeoutError:
                return {"error": f"Approval for '{tool_name}' timed out."}
            if status["status"] != "approved":
                return {
                    "error": f"Tool execution denied: {status.get('reason', 'No reason.')}"
                }

        # 6. Build code from template
        template = tool_obj.code_template or ""
        params_json = json.dumps(params)

        if template.strip():
            code = template.replace("{params}", params_json)
            code = code.replace("\\n", "\n")
        else:
            code = "import json\n"
            code += f"params = {params_json}\n"
            code += "print(json.dumps(params))\n"

        # 7. Execute in sandbox
        result = self.sandbox.execute(code, language=tool_obj.language)

        AuditLogger.log(
            "AGENT_TOOL_EXECUTED",
            {
                "tool": tool_name,
                "user": self.current_user.username,
                "execution_id": result.get("execution_id"),
            },
        )

        return {
            "tool": tool_name,
            "parameters": params,
            "execution_id": result.get("execution_id"),
            "stdout": result.get("stdout"),
            "stderr": result.get("stderr"),
            "exit_code": result.get("exit_code"),
        }

    def discover_tool(self, name: str, description: str, language: str = "python",
                      parameters_schema: dict = None,
                      code_template: str = None) -> Dict[str, Any]:
        existing = self.db.query(Tool).filter(Tool.name == name).first()
        if existing:
            return {"error": f"Tool '{name}' already exists."}

        tool = Tool(
            name=name,
            description=description,
            language=language,
            parameters_schema=parameters_schema or {},
            code_template=code_template or "",
        )
        self.db.add(tool)
        self.db.commit()
        self.db.refresh(tool)

        # Grant permission to all standard roles
        for role in ("operator", "admin", "approver"):
            self.db.add(ToolPermission(
                tool_id=tool.id,
                role=role,
                allowed=1,
                requires_approval=0,
            ))
        self.db.commit()

        AuditLogger.log("TOOL_DISCOVERED", {"tool_id": tool.id, "name": name})
        return {"message": f"Tool '{name}' registered.", "tool_id": tool.id}

    def list_tools(self) -> List[Dict]:
        tools = self.db.query(Tool).filter(Tool.is_active == 1).all()
        return [
            {
                "id": t.id,
                "name": t.name,
                "description": t.description,
                "language": t.language,
            }
            for t in tools
        ]

    def delete_tool(self, name: str) -> Dict[str, Any]:
        tool = self.db.query(Tool).filter(Tool.name == name).first()
        if not tool:
            return {"error": f"Tool '{name}' not found."}
        self.db.query(ToolPermission).filter(ToolPermission.tool_id == tool.id).delete()
        self.db.delete(tool)
        self.db.commit()
        AuditLogger.log("TOOL_DELETED", {"name": name})
        return {"message": f"Tool '{name}' deleted."}
