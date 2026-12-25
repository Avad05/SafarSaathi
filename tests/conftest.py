from pathlib import Path

import pytest

from app import orchestrator, reminding
from app.sessions.limits import Limits, limits
from app.sessions.reminders import reminders
from app.transit.alerts import alerts
from app.transit.buses import Buses
from app.transit.fares import Fares, fares


@pytest.fixture(autouse=True)
def no_real_data(monkeypatch, tmp_path):
    """Tests must not depend on the bus timetable that happens to be on this computer, or touch
    the reminders of the bot that runs on it."""
    monkeypatch.setattr(orchestrator, "buses", Buses(Path("no-such-file.sqlite")))
    monkeypatch.setattr(reminding, "buses", Buses(Path("no-such-file.sqlite")))

    async def no_alerts():
        return []

    monkeypatch.setattr(alerts, "_fetch", no_alerts)
    monkeypatch.setattr(alerts, "_fetched", float("-inf"))
    monkeypatch.setattr(reminders, "_path", tmp_path / "reminders.sqlite")
    monkeypatch.setattr(reminders, "_secret", "a token for tests")
    monkeypatch.setattr(reminders, "_open", None)
    monkeypatch.setattr(limits, "__dict__", Limits().__dict__)
    monkeypatch.setattr(fares, "__dict__", Fares(tmp_path).__dict__)
