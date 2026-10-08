"""
Frame — the unit of data flowing through the perception pipeline.

A Frame is a decoded image plus provenance: which source produced it,
what its index is in the stream, when it was captured. It deliberately
does NOT know about detections, projections, or events. That separation
is what lets us swap sources and detectors independently.
"""
from dataclasses import dataclass, field
from typing import Any, Dict
import time

import numpy as np


@dataclass
class Frame:
    data: np.ndarray            # HxWx3, BGR, uint8 (OpenCV convention)
    index: int                  # position in the stream, 0-based
    source_id: str              # which source produced it
    timestamp: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def shape(self):
        return self.data.shape
