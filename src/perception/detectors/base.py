"""
Detector — abstract interface for object detection.

A detector takes a Frame and returns a list of Detections. It knows
nothing about projection, event emission, or missions. Same contract
whether the implementation is a motion detector, a YOLO model, or a
test stub.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

from src.perception.frame import Frame


@dataclass
class Detection:
    bbox: Tuple[int, int, int, int]      # (x, y, w, h) in pixels
    class_name: str                       # "person", "vehicle", "drone", "unknown"
    confidence: float                     # 0.0 – 1.0
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def center(self) -> Tuple[float, float]:
        x, y, w, h = self.bbox
        return (x + w / 2.0, y + h / 2.0)

    @property
    def area(self) -> int:
        _, _, w, h = self.bbox
        return int(w * h)


class Detector(ABC):
    @abstractmethod
    def detect(self, frame: Frame) -> List[Detection]:
        """Return zero or more detections for this frame."""
