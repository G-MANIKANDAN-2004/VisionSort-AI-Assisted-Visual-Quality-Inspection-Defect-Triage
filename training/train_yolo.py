"""Train and evaluate a YOLO defect detector for ONE product category.

pip install ultralytics
python training/train_yolo.py --category "Metal / steel" --epochs 80

The best weights are copied to models/<category-slug>.pt, which the backend loads automatically.
Label images first (e.g. with Roboflow or CVAT) and export in YOLO format.
"""
import argparse, shutil
from pathlib import Path
from ultralytics import YOLO

ap = argparse.ArgumentParser()
ap.add_argument("--category", required=True)
ap.add_argument("--data", default="training/data.yaml")
ap.add_argument("--epochs", type=int, default=80)
ap.add_argument("--imgsz", type=int, default=640)
ap.add_argument("--base", default="yolov8n.pt", help="pretrained weights (transfer learning)")
a = ap.parse_args()

model = YOLO(a.base)
model.train(data=a.data, epochs=a.epochs, imgsz=a.imgsz, project="training/runs", name="exp",
            hsv_v=0.4, degrees=10, fliplr=0.5)  # augmentation: brightness, rotation, flip
metrics = model.val(data=a.data, split="test")
print(f"precision={metrics.box.mp:.3f} recall={metrics.box.mr:.3f} mAP50={metrics.box.map50:.3f} mAP50-95={metrics.box.map:.3f}")

slug = "".join(c.lower() if c.isalnum() else "_" for c in a.category)
Path("models").mkdir(exist_ok=True)
shutil.copy(Path(model.trainer.best), f"models/{slug}.pt")
print(f"Saved models/{slug}.pt")
