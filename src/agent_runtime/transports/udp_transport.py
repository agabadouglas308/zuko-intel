"""
UDP transport — used to talk to the simulator today, and to any
UDP-speaking flight controller or bridge in the field.

This is the transport that works without hardware.
"""

import asyncio
import logging
from typing import Any, Dict, Optional

from src.agent_runtime.transports.base import Transport, TransportError

logger = logging.getLogger("agent.transport.udp")


class UdpTransport(Transport):
    kind = "udp"

    def __init__(
        self,
        local_host: str = "127.0.0.1",
        local_port: int = 0,
        remote_host: str = "127.0.0.1",
        remote_port: int = 14550,
    ):
        self.local_host = local_host
        self.local_port = local_port
        self.remote_host = remote_host
        self.remote_port = remote_port
        self._transport = None
        self._protocol = None
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._connected = False

    async def open(self) -> None:
        loop = asyncio.get_running_loop()

        class _Protocol(asyncio.DatagramProtocol):
            def __init__(self, queue):
                self.queue = queue

            def datagram_received(self, data: bytes, addr) -> None:
                try:
                    self.queue.put_nowait(data)
                except asyncio.QueueFull:
                    logger.warning("UDP receive queue full — dropping packet")

            def error_received(self, exc) -> None:
                logger.warning("UDP error: %s", exc)

        try:
            self._transport, self._protocol = await loop.create_datagram_endpoint(
                lambda: _Protocol(self._queue),
                local_addr=(self.local_host, self.local_port),
            )
        except OSError as e:
            raise TransportError(f"UDP open failed: {e}") from e

        self._connected = True
        logger.info(
            "UDP transport open (local=%s:%s remote=%s:%s)",
            self.local_host, self.local_port,
            self.remote_host, self.remote_port,
        )

    async def close(self) -> None:
        if self._transport:
            self._transport.close()
            self._transport = None
        self._connected = False
        logger.info("UDP transport closed")

    async def send(self, data: bytes) -> None:
        if not self._transport:
            raise TransportError("UDP transport not open")
        try:
            self._transport.sendto(data, (self.remote_host, self.remote_port))
        except Exception as e:
            raise TransportError(f"UDP send failed: {e}") from e

    async def receive(self, timeout: float = 0.5) -> Optional[bytes]:
        try:
            return await asyncio.wait_for(self._queue.get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None

    def is_connected(self) -> bool:
        return self._connected and self._transport is not None

    def info(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "local_host": self.local_host,
            "local_port": self.local_port,
            "remote_host": self.remote_host,
            "remote_port": self.remote_port,
            "connected": self.is_connected(),
            "queue_depth": self._queue.qsize(),
        }
