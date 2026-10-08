"""
SyntheticSource — generates frames containing moving rectangles.

Used for tests and for demos where no camera or video file is available.
The rectangles are the "objects" that a Detector will find, so the
whole pipeline can be exercised without any external input.

Deterministic: same seed → same frames.
"""
import time
from typing import List, Optional, Tuple

import numpy as np

from src.perception.frame import Frame
from src.perception.sources.base import FrameSource


class SyntheticSource(FrameSource):
    def __init__(
        self,
        width: int = 640,
        height: int = 480,
        num_frames: int = 60,
        num_objects: int = 1,
        fps: float = 30.0,
        source_id: str = "synthetic-01",
        seed: int = 42,
    ):
        self.width = width
        self.height = height
        self.num_frames = num_frames
        self.num_objects = num_objects
        self.fps = fps
        self._source_id = source_id
        self.rng = np.random.default_rng(seed)
        self._index = 0

    @property
    def source_id(self) -> str:
        return self._source_id

    def open(self) -> None:
        self._index = 0

    def read(self) -> Optional[Frame]:
        if self._index >= self.num_frames:
            return None

        # Static background with slight noise
        frame = np.full((self.height, self.width, 3), 40, dtype=np.uint8)
        noise = self.rng.integers(0, 12, size=(self.height, self.width, 3), dtype=np.uint8)
        frame = np.clip(frame.astype(np.int16) + noise, 0, 255).astype(np.uint8)

        # Moving rectangles — position is a function of frame index
        t = self._index
        for i in range(self.num_objects):
            # Each object moves along its own sinusoid
            phase = (2 * np.pi / self.num_frames) * t + (i * 2.1)
            cx = int(self.width * (0.5 + 0.35 * np.sin(phase)))
            cy = int(self.height * (0.5 + 0.25 * np.cos(phase * 1.3)))
            w, h = 60, 40
            x0 = max(0, cx - w // 2)
            y0 = max(0, cy - h // 2)
            x1 = min(self.width, x0 + w)
            y1 = min(self.height, y0 + h)
            # Bright rectangle on dark background → motion detector finds it
            frame[y0:y1, x0:x1] = (240, 240, 240)

        f = Frame(
            data=frame,
            index=self._index,
            source_id=self._source_id,
            timestamp=time.time(),
            metadata={"synthetic": True, "fps": self.fps},
        )
        self._index += 1
        return f

    def close(self) -> None:
        self._index = 0
