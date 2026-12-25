"""Keep disposable desktop libraries separate from running Iris instances."""

import sys

import pytest


@pytest.fixture(autouse=True)
def isolated_chrome_listener(monkeypatch: pytest.MonkeyPatch) -> None:
    # Non-Qt tests should not import PySide6 just to reserve an ephemeral port.
    if "iris.ui.clip_bridge" in sys.modules:
        monkeypatch.setattr("iris.ui.clip_bridge.ChromeDrop.port", 0)
