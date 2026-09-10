class SandboxConfig:
    # CPU limit (cores)
    CPU_LIMIT: float = 0.5

    # Memory limit (MB)
    MEMORY_LIMIT_MB: int = 256

    # Timeout (seconds)
    TIMEOUT_SECONDS: int = 30
    EXECUTION_TIMEOUT_SECONDS: int = 30

    # Disk limit (MB)
    DISK_LIMIT_MB: int = 100

    # Process limits
    MAX_PROCESSES: int = 64
    MAX_FILE_HANDLES: int = 256

    # Network
    NETWORK_ENABLED: bool = False

    # Concurrency
    MAX_CONCURRENT: int = 5
    MAX_CONCURRENT_EXECUTIONS: int = 5

    # Rate limiting
    RATE_LIMIT_REQUESTS: int = 100
    RATE_LIMIT_WINDOW_SECONDS: int = 60

    # Output storage
    OUTPUT_DIR: str = "sandbox_outputs"
    MAX_OUTPUT_STORAGE_GB: int = 5
    OUTPUT_RETENTION_DAYS: int = 7
