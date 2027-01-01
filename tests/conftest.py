"""Fixtures for the integration tests."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def integration_path(hass, tmp_path):
    import custom_components

    monkey_path = str(Path(__file__).resolve().parents[1] / "custom_components")
    custom_components.__path__.append(monkey_path)
    yield
    custom_components.__path__.remove(monkey_path)


@pytest.fixture(scope="session", autouse=True)
def mock_bluetooth_adapters():
    """This integration does not use Bluetooth."""
