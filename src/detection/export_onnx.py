"""Export a YOLO checkpoint to ONNX next to it (pipeline stages ``export_onnx_panel`` / ``_defect``)."""

import sys
from pathlib import Path

from ultralytics import YOLO

from src.common import params as _params

P = _params.load()
PD = P["detection"]


def main(key):
    best = Path(PD[key]["best"]).resolve()
    assert best.exists(), f"checkpoint not found: {best}"
    exported = Path(YOLO(str(best)).export(format="onnx", imgsz=PD["imgsz"]))
    print("exported", exported)


if __name__ == "__main__":
    main(sys.argv[1])
