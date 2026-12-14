"""Build the tiny smoke-test datasets under .smoke/ from the real prepared data.

Read-only on the real data: it only copies a handful of files. Smoke results are wiring checks,
never scientific results.
"""

import shutil
from pathlib import Path

from src.common import params as _params

P = _params.load("smoke")
S = _params.load("full")["smoke"]
IMAGES = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}


def classification(source, dest, per_class):
    copied = 0
    if dest.exists():
        shutil.rmtree(dest)
    for split in ("train", "val", "test"):
        for class_dir in sorted(p for p in (source / split).iterdir() if p.is_dir()):
            files = sorted(
                f for f in class_dir.iterdir() if f.suffix.lower() in IMAGES
            )[:per_class]
            target = dest / split / class_dir.name
            target.mkdir(parents=True, exist_ok=True)
            for f in files:
                shutil.copy2(f, target / f.name)
                copied += 1
    return copied


def detection(source, dest, val_name, count, name):
    root = Path(dest) / name
    if root.exists():
        shutil.rmtree(root)
    names = {"train": "train", "val": val_name, "test": "test"}
    for out_split, src_split in names.items():
        images = sorted(
            f
            for f in (source / src_split / "images").iterdir()
            if f.suffix.lower() in IMAGES
        )[:count]
        (root / out_split / "images").mkdir(parents=True)
        (root / out_split / "labels").mkdir(parents=True)
        for image in images:
            shutil.copy2(image, root / out_split / "images" / image.name)
            label = source / src_split / "labels" / (image.stem + ".txt")
            if label.is_file():
                shutil.copy2(label, root / out_split / "labels" / label.name)
    yaml_path = Path(dest) / f"yolo_{name}.yaml"
    yaml_path.write_text(
        f"path: {root.resolve().as_posix()}\ntrain: train/images\nval: val/images\ntest: test/images\n"
        f"nc: 1\nnames:\n  0: {name}\n",
        encoding="utf-8",
    )
    return yaml_path


def main():
    full = _params.load("full")
    count = classification(
        Path(full["paths"]["pvf10_grouped"]),
        Path(P["paths"]["pvf10_grouped"]),
        S["samples_per_class"],
    )
    data_root = Path(S["root"]) / "data"
    detection(
        Path("data/interim/panel_detection"),
        data_root,
        "val",
        S["detection_images"],
        "panel",
    )
    detection(
        Path("data/interim/defect_detection"),
        data_root,
        "valid",
        S["detection_images"],
        "defect",
    )
    print(
        f"smoke data ready: {count} classification images, detection subsets in {data_root}"
    )


if __name__ == "__main__":
    main()
