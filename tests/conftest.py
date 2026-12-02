"""Fixtures for Oxygen HRV tests."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import patch

import pytest

from custom_components.oxygen_hrv_xair_wifi.discovery import OxygenDiscovery
from custom_components.oxygen_hrv_xair_wifi.oxygen_client import (
    CannotConnect,
    OxygenHrvDevice,
)
from custom_components.oxygen_hrv_xair_wifi.oxygen_ga_parser import parse_ga

HOST = "192.168.1.6"
REAL_MAC = "C8:C9:A3:85:8B:8B"  # equals LEGACY_MAC: the maintainer's unit
OTHER_MAC = "AA:BB:CC:00:00:01"
FIRMWARE = "0.403"

# cmd?GA from a real unit (firmware 0.403).
GA = (
    "1,55,20,100,100,1,100,20,30,50,65,60,4464,2976,1488,0,0,50,100,2,120,10,15\n"
    "0,0,0,0,1,0,0,0,0\n220,504,4464,4464,130\n0"
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/ in every test."""


class FakeNetwork:
    """The units that answer discovery, and which hosts answer cmd?GA."""

    def __init__(self) -> None:
        self.units: list[OxygenDiscovery] = []
        self.unreachable: set[str] = set()
        self.scans: list[list[str]] = []

    def add(
        self, host: str = HOST, mac: str = REAL_MAC, firmware: str = FIRMWARE
    ) -> None:
        self.units.append(OxygenDiscovery(host, mac, firmware))


@pytest.fixture
def fake_net() -> Generator[FakeNetwork]:
    """Patch UDP discovery and the HTTP client with an in-memory network."""
    net = FakeNetwork()

    async def _scan(hass, targets, scan_time, wanted_host=None):
        net.scans.append(list(targets))
        return {
            unit.mac: unit
            for unit in net.units
            if wanted_host is None or unit.host == wanted_host
        }

    async def _fetch_state(self: OxygenHrvDevice) -> None:
        host = self.host.removeprefix("http://")
        if host in net.unreachable:
            self.device_connected = False
            raise CannotConnect(f"unreachable {host}")
        self.ga_data = parse_ga(GA)
        self.ga_data.validate()
        self.device_connected = True

    with (
        patch(
            "custom_components.oxygen_hrv_xair_wifi.discovery._async_scan", new=_scan
        ),
        patch.object(OxygenHrvDevice, "fetch_state", _fetch_state),
    ):
        yield net
