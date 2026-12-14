"""Isolated copies of the scientific MLflow registry for tests and controlled-training rehearsals.

The real ``mlflow.db`` is only READ (SQLite backup API in read-only mode). The copy keeps the four registered
models, their ``champion`` aliases and their tags, so a real FastAPI can resolve and verify the historical
champions from it, while candidates, promotions and rollbacks happen in the copy only.
"""

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def registry_copy(dest_dir, source=None):
    """Copy the registry to ``dest_dir`` and point its experiments to ``dest_dir/artifacts``. Returns (uri, artifacts)."""
    source = Path(source or ROOT / "mlflow.db")
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    artifacts = dest_dir / "artifacts"
    artifacts.mkdir(exist_ok=True)
    database = dest_dir / "registry.db"
    if database.exists():
        raise FileExistsError(f"refusing to overwrite {database}")
    reader = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
    writer = sqlite3.connect(database)
    try:
        reader.backup(writer)
        for (experiment_id,) in writer.execute("select experiment_id from experiments").fetchall():
            writer.execute(
                "update experiments set artifact_location=? where experiment_id=?",
                ((artifacts / str(experiment_id)).as_uri(), experiment_id),
            )
        writer.commit()
    finally:
        reader.close()
        writer.close()
    return f"sqlite:///{database.as_posix()}", artifacts
