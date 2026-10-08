"""
NullDetector — always returns no detections.

Used to prove a pipeline runs without any real detection logic, and
as a safe default in tests that only care about the source side.
"""
from typing import List

from src.perception.detectors.base import Detection, Detector
from src.perception.frame import Frame


class NullDetector(Detector):
    def detect(self, frame: Frame) -> List[Detection]:
        return []
