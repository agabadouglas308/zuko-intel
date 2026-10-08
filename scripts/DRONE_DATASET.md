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

## Training

    python scripts/train_drone_detector.py --epochs 100

On CPU this takes hours. On a modest GPU (RTX 3060+), ~30-60 min for
100 epochs on 500 frames.

## Inference

Once `models/drone_yolov8n.pt` exists, the CLI auto-discovers it:

    python -m src.perception.cli \
        --source video --path drone_footage.mp4 \
        --detector yolo --sensor-id drone-cam-01 \
        --emit jsonl --output logs/drone_events.jsonl

Every detection will have `object_class: "drone"`.
