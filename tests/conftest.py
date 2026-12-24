from pathlib import Path

import pytest

from app import orchestrator
from app.transit.buses import Buses


@pytest.fixture(autouse=True)
def no_real_buses(monkeypatch):
    """Tests must not depend on the bus timetable that happens to be on this computer."""
    monkeypatch.setattr(orchestrator, "buses", Buses(Path("no-such-file.sqlite")))
