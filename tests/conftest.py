"""Test isolation: no test may write the real prediction log or evaluate against real monitoring data."""

import pytest


@pytest.fixture(autouse=True)
def isolated_monitoring(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARVISION_MONITOR_DB", str(tmp_path / "monitoring.sqlite3"))
    monkeypatch.setenv("SOLARVISION_MONITOR_ORIGIN", "test")
    monkeypatch.setenv("SOLARVISION_MONITOR", "off")  # no background evaluator thread inside unit tests
    monkeypatch.setenv("SOLARVISION_DISABLE_GPU_METRICS", "1")
