"""
VideoFileSource — reads frames from a video file via OpenCV.

Uses cv2.VideoCapture, which also accepts an RTSP URL, so this class
doubles as a network stream reader when you pass an rtsp:// URL.
"""
import logging
import time
from typing import Optional

from src.perception.frame import Frame
from src.perception.sources.base import FrameSource

logger = logging.getLogger("perception.source.video")


class VideoFileSource(FrameSource):
    def __init__(
        self,
        path: str,
        source_id: str = "cam-01",
        fps_override: Optional[float] = None,
        loop: bool = False,
    ):
        self.path = path
        self._source_id = source_id
        self.fps_override = fps_override
        self.loop = loop
        self._cap = None
        self._index = 0

    @property
    def source_id(self) -> str:
        return self._source_id

    def open(self) -> None:
        if self._cap is not None:
            return
        import cv2  # local import keeps opencv optional at module load
        self._cap = cv2.VideoCapture(self.path)
        if not self._cap.isOpened():
            raise RuntimeError(f"Cannot open video source: {self.path}")
        logger.info("Video source opened: %s", self.path)

    def read(self) -> Optional[Frame]:
        if self._cap is None:
            raise RuntimeError("VideoFileSource.read() called before open()")

        ok, data = self._cap.read()
        if not ok:
            if self.loop:
                self._cap.set(0, 0)  # seek to start
                ok, data = self._cap.read()
                if not ok:
                    return None
            else:
                return None

        frame = Frame(
            data=data,
            index=self._index,
            source_id=self._source_id,
            timestamp=time.time(),
            metadata={"path": self.path},
        )
        self._index += 1
        return frame

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None
            logger.info("Video source closed: %s", self.path)
