from collections.abc import Iterator

import pytest

from fakes import INFO, FakeHub, FakeSandbox, content
from lazaret_ml import cli


@pytest.fixture(autouse=True)
def fake_hub(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeHub]:
    """Every test gets a fake Hub, so nothing reaches the network."""
    hub = FakeHub()
    monkeypatch.setattr(cli, "_hub", lambda settings: hub)
    yield hub


@pytest.fixture(autouse=True)
def fake_sandbox(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeSandbox]:
    """Every test gets a fake sandbox, so no container ever starts."""
    sandbox = FakeSandbox(contents={f.path: content(f.path) for f in INFO.files})
    monkeypatch.setattr(cli, "_sandbox", lambda settings: sandbox)
    yield sandbox
