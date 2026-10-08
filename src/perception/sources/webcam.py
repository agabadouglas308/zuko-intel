"""
WebcamSource — reads frames from a local camera device.

On Linux this is /dev/video0 (or whatever index you pass). On macOS
it's 0 for the built-in camera. Same interface as VideoFileSource.
"""
import logging
import time
from typing import Optional

from src.perception.frame import Frame
from src.perception.sources.base import FrameSource

logger = logging.getLogger("perception.source.webcam")


class WebcamSource(FrameSource):
    def __init__(self, device: int = 0, source_id: str = "webcam-01"):
        self.device = device
        self._source_id = source_id
        self._cap = None
        self._index = 0

    @property
    def source_id(self) -> str:
        return self._source_id

    def open(self) -> None:
        if self._cap is not None:
            return
        import cv2
        self._cap = cv2.VideoCapture(self.device)
        if not self._cap.isOpened():
            raise RuntimeError(f"Cannot open webcam device {self.device}")
        logger.info("Webcam source opened: %s", self.device)

    def read(self) -> Optional[Frame]:
        if self._cap is None:
            raise RuntimeError("WebcamSource.read() called before open()")
        ok, data = self._cap.read()
        if not ok:
            return None
        frame = Frame(
            data=data,
            index=self._index,
            source_id=self._source_id,
            timestamp=time.time(),
            metadata={"device": self.device},
        )
        self._index += 1
        return frame

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None
