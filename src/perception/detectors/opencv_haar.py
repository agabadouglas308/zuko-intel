"""
OpenCVHaarFaceDetector — frontal face detection via Haar cascades.

Uses the cascade bundled with opencv-python-headless. No model
download, works offline.

Honest limitations:
  - Frontal faces only. Profile, tilted, or occluded faces are missed.
  - False positives on high-contrast textures.
  - Classical detector, not deep learning.

Emitted class: "person".
"""
import logging
from typing import Dict, List

from src.perception.detectors.base import Detection, Detector
from src.perception.frame import Frame

logger = logging.getLogger("perception.detector.haar")


class OpenCVHaarFaceDetector(Detector):
    def __init__(
        self,
        scale_factor: float = 1.1,
        min_neighbors: int = 5,
        min_size: tuple = (30, 30),
    ):
        import cv2
        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        self.cascade = cv2.CascadeClassifier(cascade_path)
        if self.cascade.empty():
            raise RuntimeError(
                f"Failed to load Haar cascade from {cascade_path}. "
                "Reinstall opencv-python-headless."
            )
        self.scale_factor = scale_factor
        self.min_neighbors = min_neighbors
        self.min_size = min_size

    def detect(self, frame: Frame) -> List[Detection]:
        import cv2
        gray = cv2.cvtColor(frame.data, cv2.COLOR_BGR2GRAY)
        faces = self.cascade.detectMultiScale(
            gray,
            scaleFactor=self.scale_factor,
            minNeighbors=self.min_neighbors,
            minSize=self.min_size,
        )
        return [
            Detection(
                bbox=(int(x), int(y), int(w), int(h)),
                class_name="person",
                confidence=0.7,
                extra={"detector": "haar_face", "kind": "frontal_face"},
            )
            for (x, y, w, h) in faces
        ]

    def info(self) -> Dict:
        return {"kind": "haar_face"}
