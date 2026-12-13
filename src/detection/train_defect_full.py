
from pathlib import Path
import torch
from ultralytics import YOLO

from src.common import params as _params
from src.common import tracking

P = _params.load()
PD = P["detection"]
# Absolute project avoids Ultralytics prefixing relative projects with runs/detect/.
PROJECT = str(Path(PD["defect"]["project"]).resolve())

DATA_YAML = Path(PD["defect"]["data"]).resolve()

PILOT_MODEL = Path(PD["defect"]["init_weights"]).resolve()

assert DATA_YAML.exists(), "Dataset YAML introuvable"
assert PILOT_MODEL.exists(), "Checkpoint pilote introuvable"
assert torch.cuda.is_available(), "CUDA non disponible"

print("\nSOLARVISION - DEFECT DETECTION FULL TRAINING")
print("=" * 60)
print("GPU:", torch.cuda.get_device_name(0))
print("Initial checkpoint:", PILOT_MODEL)

model = YOLO(str(PILOT_MODEL))

tracking.guard_output(PD["defect"]["best"])
tracking.configure_yolo_logging(PD["defect"]["name"])

results = model.train(
    data=str(DATA_YAML),
    epochs=PD["epochs"],
    imgsz=PD["imgsz"],
    batch=PD["batch"],
    device=int(PD["device"]),
    workers=0,
    optimizer=PD["optimizer"],
    lr0=PD["lr0"],
    patience=PD["patience"],
    project=PROJECT,
    name=PD["defect"]["name"],
    exist_ok=PD["defect"]["exist_ok"],
    seed=P["seed"],
    plots=True,
    amp=True,
)

print("\n" + "=" * 60)
print("FULL TRAINING COMPLETED")
print("Results directory:", results.save_dir)
print(
    "Best checkpoint:",
    Path(results.save_dir) / "weights" / "best.pt"
)
print("=" * 60)

# Provenance tags + checkpoint md5 on the run created by Ultralytics' MLflow callback.
RUN_ID = tracking.finalize_yolo_run(
    PD["defect"]["name"], Path(results.save_dir) / "weights" / "best.pt", "data/interim/defect_detection",
    extra={"model": "yolo11n", "task": "defect_detection"},
)
print("MLflow run:", RUN_ID)
