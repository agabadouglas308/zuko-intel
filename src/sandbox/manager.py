import os
import json
import time
import uuid
import subprocess
from datetime import datetime
from typing import Dict, Any, Optional

from src.sandbox.config import SandboxConfig
from src.governance.audit_logger import AuditLogger
from src.util.time import utcnow


class SandboxManager:
    def __init__(self):
        self.output_dir = SandboxConfig.OUTPUT_DIR
        os.makedirs(self.output_dir, exist_ok=True)
        self.uid = os.getuid()
        self.gid = os.getgid()

    def execute(self, code: str, language: str = "python", timeout: int = None,
                memory_mb: int = None, cpu_cores: float = None) -> Dict[str, Any]:
        execution_id = str(uuid.uuid4())[:8]
        timeout = timeout or SandboxConfig.TIMEOUT_SECONDS
        memory_mb = memory_mb or SandboxConfig.MEMORY_LIMIT_MB
        cpu_cores = cpu_cores or SandboxConfig.CPU_LIMIT

        # Use stdin: python3 -   reads code from stdin, no file/heredoc needed
        if language == "python":
            cmd = ["python3", "-"]
        elif language == "bash":
            cmd = ["bash", "-s"]
        else:
            raise ValueError(f"Unsupported language: {language}")

        docker_cmd = [
            "docker", "run", "--rm", "-i",
            "--name", f"sandbox_{execution_id}",
            "--user", f"{self.uid}:{self.gid}",
            "--read-only",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true",
            "--memory", f"{memory_mb}m",
            "--memory-swap", f"{memory_mb}m",
            "--cpus", str(cpu_cores),
            "--pids-limit", str(SandboxConfig.MAX_PROCESSES),
            "--ulimit", f"nofile={SandboxConfig.MAX_FILE_HANDLES}",
            "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=64m",
            "-w", "/home/sandbox",
        ]
        if not SandboxConfig.NETWORK_ENABLED:
            docker_cmd.extend(["--network", "none"])
        docker_cmd.append("zuko-sandbox:latest")
        docker_cmd.extend(cmd)

        start = time.time()
        try:
            result = subprocess.run(
                docker_cmd,
                input=code,
                capture_output=True,
                text=True,
                timeout=timeout
            )
            elapsed = time.time() - start
            output = {
                "execution_id": execution_id,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "exit_code": result.returncode,
                "execution_time": round(elapsed, 2),
                "language": language,
                "timestamp": utcnow().isoformat() + "Z"
            }
            self._save_output(execution_id, output)
            AuditLogger.log("SANDBOX_EXECUTION", {
                "execution_id": execution_id,
                "exit_code": result.returncode
            })
            return output
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "kill", f"sandbox_{execution_id}"], capture_output=True)
            output = {
                "execution_id": execution_id,
                "stdout": "",
                "stderr": f"Timeout after {timeout}s",
                "exit_code": -1,
                "execution_time": timeout,
                "language": language,
                "timestamp": utcnow().isoformat() + "Z"
            }
            self._save_output(execution_id, output)
            AuditLogger.log("SANDBOX_TIMEOUT", {"execution_id": execution_id})
            return output
        except Exception as e:
            return {
                "execution_id": execution_id,
                "stdout": "",
                "stderr": f"Sandbox error: {str(e)}",
                "exit_code": -2,
                "execution_time": 0,
                "language": language,
                "timestamp": utcnow().isoformat() + "Z"
            }

    def _save_output(self, execution_id: str, output: Dict[str, Any]):
        os.makedirs(self.output_dir, exist_ok=True)
        with open(os.path.join(self.output_dir, f"{execution_id}.json"), 'w') as f:
            json.dump(output, f, indent=2)
        self._prune_outputs()

    def _prune_outputs(self):
        files = sorted(
            [f for f in os.listdir(self.output_dir) if f.endswith('.json')],
            key=lambda f: os.path.getmtime(os.path.join(self.output_dir, f))
        )
        total = sum(os.path.getsize(os.path.join(self.output_dir, f)) for f in files) / (1024 * 1024)
        max_mb = SandboxConfig.MAX_OUTPUT_STORAGE_GB * 1024
        while total > max_mb and len(files) > 1:
            oldest = files.pop(0)
            os.remove(os.path.join(self.output_dir, oldest))
            total = sum(os.path.getsize(os.path.join(self.output_dir, f)) for f in files) / (1024 * 1024)

    def get_output(self, execution_id: str) -> Optional[Dict]:
        path = os.path.join(self.output_dir, f"{execution_id}.json")
        if os.path.exists(path):
            with open(path) as f:
                return json.load(f)
        return None

    def list_outputs(self, limit: int = 50) -> list:
        files = sorted(
            [f for f in os.listdir(self.output_dir) if f.endswith('.json')],
            key=lambda f: os.path.getmtime(os.path.join(self.output_dir, f)),
            reverse=True
        )[:limit]
        results = []
        for f in files:
            with open(os.path.join(self.output_dir, f)) as fh:
                data = json.load(fh)
                results.append({
                    "execution_id": data.get("execution_id"),
                    "language": data.get("language"),
                    "exit_code": data.get("exit_code"),
                    "timestamp": data.get("timestamp"),
                    "size": os.path.getsize(os.path.join(self.output_dir, f))
                })
        return results
