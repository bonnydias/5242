import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from towerwatch.config import load_config  # noqa: E402


@pytest.fixture
def cfg(tmp_path):
    c = load_config(tmp_path / "missing.yaml")  # defaults only
    c["storage"]["db_path"] = str(tmp_path / "t.db")
    c["storage"]["debug_dir"] = str(tmp_path / "debug")
    c["storage"]["report_path"] = str(tmp_path / "report.html")
    c["alerts"]["channels"] = {"console": False, "desktop": False}
    c["search"]["polite_delay_seconds"] = [0, 0]
    return c
