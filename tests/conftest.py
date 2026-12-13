from collections.abc import Iterator

import pytest

from fakes import FakeHub
from lazaret_ml import cli


@pytest.fixture(autouse=True)
def fake_hub(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeHub]:
    """Every test gets a fake Hub, so nothing reaches the network."""
    hub = FakeHub()
    monkeypatch.setattr(cli, "_hub", lambda settings: hub)
    yield hub
