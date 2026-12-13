
from pathlib import Path
import torch
from ultralytics import YOLO

from src.common import params as _params
from src.common import tracking

P = _params.load()
PD = P["detection"]
PROJECT = PD["panel"]["project"]
if _params.profile() != "full":
    PROJECT = str(Path(PROJECT).resolve())

DATA_YAML = Path(PD["panel"]["data"]).resolve()

assert DATA_YAML.exists(), f"Dataset YAML introuvable : {DATA_YAML}"
assert torch.cuda.is_available(), "CUDA non disponible"

print("\nSOLARVISION - YOLO PANEL FULL TRAINING")
print("=" * 60)
print("GPU:", torch.cuda.get_device_name(0))
print("Dataset:", DATA_YAML)

# Initialisation depuis les poids pré-entraînés
# pour un entraînement complet indépendant du pilote.
model = YOLO(PD["panel"]["init_weights"])

tracking.guard_output(PD["panel"]["best"])
tracking.configure_yolo_logging(PD["panel"]["name"])

results = model.train(
    data=str(DATA_YAML),
    epochs=PD["epochs"],
    imgsz=PD["imgsz"],
    batch=PD["batch"],
    device=int(PD["device"]),
    workers=0,
    patience=PD["patience"],
    optimizer=PD["optimizer"],
    lr0=PD["lr0"],
    project=PROJECT,
    name=PD["panel"]["name"],
    exist_ok=PD["panel"]["exist_ok"],
    seed=P["seed"],
    plots=True,
    amp=True,
)

print("\n" + "=" * 60)
print("FULL TRAINING COMPLETED")
print("Results directory:", results.save_dir)
print("Best checkpoint:", Path(results.save_dir) / "weights" / "best.pt")
print("=" * 60)

# Provenance tags + checkpoint md5 on the run created by Ultralytics' MLflow callback.
RUN_ID = tracking.finalize_yolo_run(
    PD["panel"]["name"], Path(results.save_dir) / "weights" / "best.pt", "data/interim/panel_detection",
    extra={"model": "yolo11n", "task": "panel_detection"},
)
print("MLflow run:", RUN_ID)
