"""
YoloDetector — YOLO-based object detector (optional).

Guarded import: if `ultralytics` is not installed, constructing this
class raises a clear error. This keeps the dependency optional while
the interface stays real.

    pip install ultralytics

Maps COCO class names into ZukoIntel's vocabulary:

    person, bicycle, car, motorcycle, bus, truck → person / vehicle
    bird, cat, dog, ... → unknown
    airplane, drone (if the model supports it) → drone
    everything else → unknown
"""
import logging
from typing import Dict, List, Optional

from src.perception.detectors.base import Detection, Detector
from src.perception.frame import Frame

logger = logging.getLogger("perception.detector.yolo")


# COCO → ZukoIntel class mapping. Only the classes that matter for the
# current mission vocabulary are listed; everything else falls through
# to "unknown".
_COCO_TO_ZUKO: Dict[str, str] = {
    "person": "person",
    "bicycle": "vehicle",
    "car": "vehicle",
    "motorcycle": "vehicle",
    "bus": "vehicle",
    "truck": "vehicle",
    "airplane": "drone",
    "bird": "unknown",
    "boat": "vehicle",
}


class YoloDetector(Detector):
    def __init__(
        self,
        model_path: str = "yolov8n.pt",
        conf_threshold: float = 0.35,
        device: Optional[str] = None,
        class_map: Optional[Dict[str, str]] = None,
    ):
        try:
            from ultralytics import YOLO  # noqa: F401
        except ImportError as e:
            raise ImportError(
                "YoloDetector requires the 'ultralytics' package. "
                "Install with: pip install ultralytics"
            ) from e

        from ultralytics import YOLO
        self.model = YOLO(model_path)
        self.conf_threshold = conf_threshold
        self.device = device
        self.class_map = {**_COCO_TO_ZUKO, **(class_map or {})}
        logger.info("YOLO model loaded: %s", model_path)

    def detect(self, frame: Frame) -> List[Detection]:
        results = self.model.predict(
            frame.data,
            conf=self.conf_threshold,
            device=self.device,
            verbose=False,
        )
        detections: List[Detection] = []
        for r in results:
            names = r.names  # {class_id: name}
            for box in r.boxes:
                cls_id = int(box.cls[0].item())
                conf = float(box.conf[0].item())
                x1, y1, x2, y2 = [int(v) for v in box.xyxy[0].tolist()]
                coco_name = names.get(cls_id, "unknown")
                zuko_name = self.class_map.get(coco_name, "unknown")
                detections.append(Detection(
                    bbox=(x1, y1, x2 - x1, y2 - y1),
                    class_name=zuko_name,
                    confidence=round(conf, 3),
                    extra={"coco_class": coco_name, "detector": "yolo"},
                ))
        return detections
