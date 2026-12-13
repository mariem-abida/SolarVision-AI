"""Synthetic PVF-10-shaped dataset for CI (no private data): .smoke/data/pvf10_grouped/{train,val,test}/<class>/*.png.

Used only with SOLARVISION_SMOKE_DATA=provided by scripts/ci_orchestration.py. Pixels are random noise: the point is to
exercise real orchestration, tracking and registry code, never to measure model quality.
"""

import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
CLASSES = [f"class_{i:02d}" for i in range(10)]
COUNTS = {"train": 4, "val": 2, "test": 2}


def main(seed=0):
    rng = np.random.default_rng(seed)
    base = ROOT / ".smoke" / "data" / "pvf10_grouped"
    for split, count in COUNTS.items():
        for index, name in enumerate(CLASSES):
            folder = base / split / name
            folder.mkdir(parents=True, exist_ok=True)
            for item in range(count):
                pixels = np.clip(rng.normal(20 * index + 40, 25, (64, 64, 3)), 0, 255).astype("uint8")
                Image.fromarray(pixels).save(folder / f"{name}_{split}_{item}.png")
    print(f"synthetic dataset written to {base}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
