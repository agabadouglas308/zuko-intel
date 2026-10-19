#!/usr/bin/env python3
"""
Train a small custom YOLO drone detector on CPU-friendly settings.

Expects a YOLO-format dataset at data/drone_dataset/ (see
scripts/DRONE_DATASET.md). Trained weights are copied to
models/drone_yolov8n.pt where the CLI auto-discovers them.
"""
import argparse
import shutil
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/drone_dataset/dataset.yaml")
    ap.add_argument("--epochs", type=int, default=50)
    ap.add_argument("--imgsz", type=int, default=416)
    ap.add_argument("--batch", type=int, default=2)
    ap.add_argument("--base", default="yolov8n.pt")
    ap.add_argument("--name", default="drone_yolov8n")
    ap.add_argument("--workers", type=int, default=0,
                    help="Keep data loading single-process to limit RAM use.")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--patience", type=int, default=10)
    args = ap.parse_args()

    try:
        from ultralytics import YOLO
    except ImportError:
        sys.exit("ultralytics not installed. See requirements.txt.")

    if not Path(args.data).exists():
        sys.exit(f"Dataset config not found at {args.data}. "
                 f"See scripts/DRONE_DATASET.md.")

    model = YOLO(args.base)
    model.train(
        data=args.data, epochs=args.epochs, imgsz=args.imgsz,
        batch=args.batch, workers=args.workers, device=args.device,
        patience=args.patience, amp=False, cache=False, name=args.name,
    )

    best = Path(f"runs/detect/{args.name}/weights/best.pt")
    if best.exists():
        dest = Path("models/drone_yolov8n.pt")
        shutil.copy2(best, dest)
        print(f"Copied trained weights to {dest}")
    else:
        print(f"Warning: expected best.pt at {best}")


if __name__ == "__main__":
    main()
