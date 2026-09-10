import json
import time
import threading
import logging
from contextlib import contextmanager
from typing import Dict, Any, Optional
from datetime import datetime

from sqlalchemy.orm import Session

from backend.models import User, ToolPermission, SandboxExecution
from src.sandbox.manager import SandboxManager
from src.governance.audit_logger import AuditLogger
from src.sandbox.config import SandboxConfig

logger = logging.getLogger("sandbox.service")


class TokenBucketRateLimiter:
    def __init__(self, capacity: int, refill_rate: float):
        self.capacity = capacity
        self.tokens = capacity
        self.refill_rate = refill_rate
        self.last_refill = time.time()
        self.lock = threading.Lock()

    def consume(self, tokens: int = 1) -> bool:
        with self.lock:
            now = time.time()
            elapsed = now - self.last_refill
            self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)
            self.last_refill = now
            if self.tokens >= tokens:
                self.tokens -= tokens
                return True
            return False


class ConcurrencyLimiter:
    def __init__(self, max_concurrent: int):
        self.semaphore = threading.Semaphore(max_concurrent)
        self.active_count = 0
        self.lock = threading.Lock()

    @contextmanager
    def acquire(self, timeout: float = 30.0):
        acquired = self.semaphore.acquire(timeout=timeout)
        if not acquired:
            raise TimeoutError("Could not acquire concurrency slot within timeout")
        with self.lock:
            self.active_count += 1
        try:
            yield
        finally:
            self.semaphore.release()
            with self.lock:
                self.active_count -= 1

    def get_active_count(self) -> int:
        with self.lock:
            return self.active_count


class SandboxService:
    """
    Governed sandbox service with rate limiting, concurrency control,
    role-based permissions, and audit logging.
    """

    def __init__(self, db: Session, current_user: User):
        self.db = db
        self.current_user = current_user
        self.sandbox_manager = SandboxManager()
        self.config = SandboxConfig()

        self.rate_limiter = TokenBucketRateLimiter(
            capacity=getattr(self.config, "RATE_LIMIT_REQUESTS", 100),
            refill_rate=getattr(self.config, "RATE_LIMIT_REQUESTS", 100)
            / max(getattr(self.config, "RATE_LIMIT_WINDOW_SECONDS", 60), 1),
        )
        self.concurrency_limiter = ConcurrencyLimiter(
            getattr(self.config, "MAX_CONCURRENT_EXECUTIONS", 5)
        )

    def check_permission(self, tool_name: str) -> bool:
        """Check if the current user's role has permission to use the tool."""
        from backend.models import Tool

        tool = self.db.query(Tool).filter(Tool.name == tool_name).first()
        if not tool:
            return False

        perm = (
            self.db.query(ToolPermission)
            .filter(
                ToolPermission.tool_id == tool.id,
                ToolPermission.role == self.current_user.role,
            )
            .first()
        )
        return perm is not None and perm.allowed == 1

    def execute_tool(
        self,
        tool_name: str,
        parameters: Dict[str, Any],
        code: str,
        language: str = "python",
    ) -> Dict[str, Any]:
        """Execute a tool with full governance."""
        # 1. Rate limiting
        if not self.rate_limiter.consume():
            self._log_failed_execution(
                tool_name, parameters, "rate_limited", "Rate limit exceeded"
            )
            return {"error": "Rate limit exceeded", "status": "rate_limited"}

        # 2. Permission check
        if not self.check_permission(tool_name):
            self._log_failed_execution(
                tool_name, parameters, "permission_denied", "Permission denied"
            )
            return {"error": "Permission denied", "status": "permission_denied"}

        # 3. Create execution record
        execution = self._create_execution_record(tool_name, parameters, "running")
        self.db.add(execution)
        self.db.commit()

        # 4. Execute with concurrency control
        try:
            with self.concurrency_limiter.acquire(timeout=30):
                start_time = time.time()
                result = self.sandbox_manager.execute(
                    code=code,
                    language=language,
                    timeout=getattr(self.config, "EXECUTION_TIMEOUT_SECONDS", 30),
                    memory_mb=getattr(self.config, "MEMORY_LIMIT_MB", 256),
                    cpu_cores=getattr(self.config, "CPU_LIMIT", 0.5),
                )
                elapsed_ms = int((time.time() - start_time) * 1000)

                execution.status = "completed"
                execution.result = {
                    "stdout": result.get("stdout"),
                    "stderr": result.get("stderr"),
                    "exit_code": result.get("exit_code"),
                }
                execution.completed_at = datetime.utcnow()
                execution.execution_time_ms = elapsed_ms
                self.db.commit()

                AuditLogger.log(
                    "SANDBOX_EXECUTION",
                    {
                        "user": self.current_user.username,
                        "tool": tool_name,
                        "execution_id": result.get("execution_id"),
                        "exit_code": result.get("exit_code"),
                    },
                )

                return {
                    "status": "completed",
                    "execution_id": result.get("execution_id"),
                    "stdout": result.get("stdout"),
                    "stderr": result.get("stderr"),
                    "exit_code": result.get("exit_code"),
                }

        except TimeoutError as e:
            execution.status = "timeout"
            execution.error_message = str(e)
            execution.completed_at = datetime.utcnow()
            self.db.commit()
            AuditLogger.log(
                "SANDBOX_TIMEOUT",
                {"user": self.current_user.username, "tool": tool_name},
            )
            return {"error": "Execution timed out", "status": "timeout"}

        except Exception as e:
            execution.status = "failed"
            execution.error_message = str(e)
            execution.completed_at = datetime.utcnow()
            self.db.commit()
            AuditLogger.log(
                "SANDBOX_FAILED",
                {
                    "user": self.current_user.username,
                    "tool": tool_name,
                    "error": str(e),
                },
            )
            return {"error": str(e), "status": "failed"}

    def _create_execution_record(
        self, tool_name: str, parameters: Dict, status: str
    ) -> SandboxExecution:
        import uuid

        return SandboxExecution(
            id=str(uuid.uuid4()),
            user_id=self.current_user.id,
            tool_name=tool_name,
            parameters=parameters,
            status=status,
            started_at=datetime.utcnow(),
        )

    def _log_failed_execution(
        self, tool_name: str, parameters: Dict, status: str, error: str
    ):
        execution = self._create_execution_record(tool_name, parameters, status)
        execution.error_message = error
        execution.completed_at = datetime.utcnow()
        self.db.add(execution)
        self.db.commit()
        AuditLogger.log(
            "SANDBOX_EXECUTION_REJECTED",
            {
                "user": self.current_user.username,
                "tool": tool_name,
                "status": status,
                "error": error,
            },
        )
