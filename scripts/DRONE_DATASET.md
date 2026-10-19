# Building a Drone Detection Dataset

To train a custom drone detector, you need labelled images of drones
in flight.

## Option A — Public dataset (fastest)

Roboflow hosts several drone datasets with YOLO export:
- https://universe.roboflow.com/search?q=drone

Export in "YOLOv8 PyTorch" format, unzip into `data/drone_dataset/`,
rename the export's `data.yaml` to `dataset.yaml`, and verify the
paths inside.

Expected layout:

    data/drone_dataset/
        dataset.yaml
        train/images/  train/labels/
        valid/images/  valid/labels/

## Option B — Collect your own

If you care about a specific drone model, collect video, extract
frames, label with CVAT or Label Studio, export YOLO format.

Minimum viable: ~500 labelled frames across varied lighting, range,
and background.

## Training on a CPU-only computer with 8 GB RAM

The script defaults are tuned for a modest CPU: YOLOv8n, 416-pixel images,
batch size 2, no dataloader worker processes, and no dataset cache. Start
with the defaults; if the machine starts swapping, use batch size 1 and
320-pixel images:

    python scripts/train_drone_detector.py

CPU training can take many hours or longer depending on the dataset and
processor. Keep free disk space for base weights and `runs/` checkpoints.
The best weights are copied to `models/drone_yolov8n.pt`.

For a smaller/faster run:

    python scripts/train_drone_detector.py --imgsz 320 --batch 1 --epochs 30

The dataset must exist before training; no drone weights are included in
the repository. Dataset quality and varied labeled examples determine
whether the resulting detector is useful.

This project currently maps class names `drone`, `UAV`, and `UAS` to the
ZukoIntel `drone` category. `UGV` and `ground_vehicle` map to `vehicle`.
Other labels map to `unknown` unless you provide an explicit class map.

## Inference

Once `models/drone_yolov8n.pt` exists, the CLI auto-discovers it:

    python -m src.perception.cli \
        --source video --path drone_footage.mp4 \
        --detector yolo --sensor-id drone-cam-01 \
        --emit jsonl --output logs/drone_events.jsonl

UAV detections are emitted as `object_class: "drone"`; UGV detections are
emitted as `object_class: "vehicle"`.
