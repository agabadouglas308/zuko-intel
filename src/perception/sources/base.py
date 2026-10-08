"""
FrameSource — abstract producer of Frames.

A source is a context manager. Open, read until read() returns None,
close. Same contract whether the frames come from a file, a webcam,
an RTSP stream, or a synthetic generator.
"""
from abc import ABC, abstractmethod
from typing import Optional

from src.perception.frame import Frame


class FrameSource(ABC):
    @property
    @abstractmethod
    def source_id(self) -> str:
        """Stable identifier for this source (e.g. 'cam-01')."""

    @abstractmethod
    def open(self) -> None:
        """Acquire resources. Idempotent."""

    @abstractmethod
    def read(self) -> Optional[Frame]:
        """Return the next frame, or None when the stream ends."""

    @abstractmethod
    def close(self) -> None:
        """Release resources. Idempotent."""

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()
