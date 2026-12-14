"""Extract data/raw/pvf10/PVF-10.zip into data/interim/pvf10 (pipeline stage ``extract_pvf10``).

Reproduces the historical extraction byte for byte, minus the members listed in
configs/pvf10_extraction_exclusions.txt. Refuses to overwrite an existing destination.
"""

import shutil
import sys
import zipfile
from pathlib import Path

ARCHIVE = Path("data/raw/pvf10/PVF-10.zip")
DEST = Path("data/interim/pvf10")
EXCLUSIONS = Path("configs/pvf10_extraction_exclusions.txt")


def main():
    if DEST.exists():
        sys.exit(f"{DEST} already exists; remove it deliberately before re-extracting.")
    skip = (
        {
            line.strip()
            for line in EXCLUSIONS.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")
        }
        if EXCLUSIONS.is_file()
        else set()
    )
    count = 0
    with zipfile.ZipFile(ARCHIVE) as archive:
        for info in archive.infolist():
            if info.is_dir() or info.filename in skip:
                continue
            target = (DEST / info.filename).resolve()
            if DEST.resolve() not in target.parents:
                sys.exit(f"unsafe archive member: {info.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, open(target, "wb") as out:
                shutil.copyfileobj(source, out)
            count += 1
    print(f"extracted {count} files to {DEST} ({len(skip)} excluded)")


if __name__ == "__main__":
    main()
