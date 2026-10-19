"""
YoloDetector — YOLO-based object detector.

Requires ultralytics. Install via the two-step pattern in
requirements.txt (CPU torch first, then ultralytics).

Class mapping policy:

    COCO has 80 classes. ZukoIntel has a small, deliberate vocabulary:
        person, vehicle, drone, unknown

    Only two COCO classes map directly:
        person      -> person
        vehicle-ish -> vehicle   (bicycle, car, motorcycle, bus, truck, boat)

    Everything else falls through to "unknown", including "airplane"
    and "bird". COCO's "airplane" is commercial aviation, not small
    multirotor drones. Mapping it to "drone" would be dishonest.

    Real drone detection requires a custom-trained model. Pass one via
    `model_path=...` and supply a `class_map` that matches its labels.
    The pipeline accepts any detector whose output uses the ZukoIntel
    vocabulary, so a custom model slots in with no other changes.
"""
import logging
from pathlib import Path
from typing import Dict, List, Optional

from src.perception.detectors.base import Detection, Detector
from src.perception.frame import Frame

logger = logging.getLogger("perception.detector.yolo")


# Conservative COCO -> ZukoIntel map. Only high-confidence mappings.
_COCO_TO_ZUKO: Dict[str, str] = {
    "person": "person",
    "bicycle": "vehicle",
    "car": "vehicle",
    "motorcycle": "vehicle",
    "bus": "vehicle",
    "truck": "vehicle",
    "boat": "vehicle",
    # Everything else -> "unknown"
}

# Optional custom model — if present, preferred over COCO baseline
_CUSTOM_MODEL_CANDIDATES = [
    "models/drone_yolov8n.pt",
    "models/yolov8n_drone.pt",
]

_DEFAULT_COCO_MODEL = "yolov8n.pt"


def _resolve_model_path(explicit: Optional[str]) -> str:
    """
    Resolution order:
      1. Explicit argument (caller knows best)
      2. Custom drone detector in models/ (if present)
      3. COCO baseline (auto-downloaded on first use)
    """
    if explicit:
        return explicit
    for candidate in _CUSTOM_MODEL_CANDIDATES:
        if Path(candidate).exists():
            logger.info("Using custom model at %s", candidate)
            return candidate
    return _DEFAULT_COCO_MODEL


class YoloDetector(Detector):
    def __init__(
        self,
        model_path: Optional[str] = None,
        conf_threshold: float = 0.35,
        device: Optional[str] = None,
        class_map: Optional[Dict[str, str]] = None,
        verbose: bool = False,
    ):
        try:
            from ultralytics import YOLO
        except ImportError as e:
            raise ImportError(
                "YoloDetector requires the 'ultralytics' package. "
                "See requirements.txt for the two-step install pattern."
            ) from e

        resolved = _resolve_model_path(model_path)
        self.model = YOLO(resolved)
        self.model_path = resolved
        self.conf_threshold = conf_threshold
        self.device = device
        self.class_map = {**_COCO_TO_ZUKO, **(class_map or {})}
        # Make a single-class custom dataset named "drone" plug-and-play.
        if class_map is None and Path(resolved).exists():
            names = self.model.names
            values = names.values() if isinstance(names, dict) else names
            for name in values:
                normalized = str(name).strip().lower()
                if normalized in {"drone", "uav", "uas"}:
                    self.class_map[str(name)] = "drone"
                elif normalized in {"ugv", "ground_vehicle", "ground vehicle"}:
                    self.class_map[str(name)] = "vehicle"
        self.verbose = verbose
        logger.info("YOLO model loaded: %s", resolved)

    def detect(self, frame: Frame) -> List[Detection]:
        results = self.model.predict(
            frame.data,
            conf=self.conf_threshold,
            device=self.device,
            verbose=self.verbose,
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
                    extra={
                        "coco_class": coco_name,
                        "detector": "yolo",
                        "model": self.model_path,
                    },
                ))
        return detections

    def info(self) -> Dict:
        return {
            "kind": "yolo",
            "model_path": self.model_path,
            "conf_threshold": self.conf_threshold,
        }
