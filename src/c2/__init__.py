"""
src/c2 — Command-and-Control integration layer.

Exposes:
    C2Event          normalized envelope
    C2Connector      abstract interface
    NullConnector    no-op
    FileConnector    JSONL audit sink
    HttpConnector    HTTP webhook
    C2Dispatcher     routing + retry
    c2_dispatcher    module-level singleton
    setup_from_env   configure the singleton from environment variables
"""
import logging
import os

from src.c2.event import (
    C2Event,
    SEVERITY_INFO,
    SEVERITY_WARNING,
    SEVERITY_CRITICAL,
    VALID_SEVERITIES,
    severity_for,
)
from src.c2.connector import (
    C2Connector,
    NullConnector,
    FileConnector,
    HttpConnector,
)
from src.c2.dispatcher import C2Dispatcher, c2_dispatcher

logger = logging.getLogger("c2")

__all__ = [
    "C2Event",
    "SEVERITY_INFO",
    "SEVERITY_WARNING",
    "SEVERITY_CRITICAL",
    "VALID_SEVERITIES",
    "severity_for",
    "C2Connector",
    "NullConnector",
    "FileConnector",
    "HttpConnector",
    "C2Dispatcher",
    "c2_dispatcher",
    "setup_from_env",
]


def setup_from_env() -> None:
    """
    Configure the singleton dispatcher from environment variables.

    C2_MODE         null | file | http          (default: null)
    C2_FILE_PATH    path for FileConnector      (default: logs/c2_events.jsonl)
    C2_HTTP_URL     URL for HttpConnector
    C2_HTTP_TOKEN   optional bearer token
    """
    mode = (os.getenv("C2_MODE") or "null").lower()
    if mode == "null":
        c2_dispatcher.set_connector(NullConnector())
    elif mode == "file":
        path = os.getenv("C2_FILE_PATH", "logs/c2_events.jsonl")
        c2_dispatcher.set_connector(FileConnector(path=path))
        logger.info("C2 mode=file, path=%s", path)
    elif mode == "http":
        url = os.getenv("C2_HTTP_URL")
        if not url:
            logger.warning("C2_MODE=http but C2_HTTP_URL missing; falling back to null")
            c2_dispatcher.set_connector(NullConnector())
            return
        token = os.getenv("C2_HTTP_TOKEN")
        c2_dispatcher.set_connector(HttpConnector(url=url, token=token))
        logger.info("C2 mode=http, url=%s", url)
    else:
        logger.warning("Unknown C2_MODE=%s; using null", mode)
        c2_dispatcher.set_connector(NullConnector())
