"""Fixtures for Oxygen HRV tests."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import httpx
import pytest

from custom_components.oxygen_hrv_xair_wifi.discovery import OxygenDiscovery

HOST = "192.168.1.6"
REAL_MAC = "C8:C9:A3:85:8B:8B"  # equals LEGACY_MAC: the maintainer's unit
OTHER_MAC = "AA:BB:CC:00:00:01"
FIRMWARE = "0.403"

# One cmd?GA per dongle firmware generation. Gen3 is a real unit (2026-12-13);
# gen1 and gen2 are built from the vendor app's indices.
GA_GEN3 = (
    "1,55,23,100,100,1,100,20,30,50,65,60,4464,2976,1488,0,0,50,100,2,120,10,15\n"
    "0,0,0,0,1,0,0,0,0\n224,470,4464,4464,130\n0"
)
GA_GEN2 = (
    "1,60,21,90,85,1,80,25,30,50,65,4464,2976,1488,1,0,50,100,2,120,10,15\n"
    "0,0,0,0,1,215,455,1200,1300,0"
)
GA_GEN1 = "1,45,20,1,90,20,4464,2976,1488,1,0,0,0,0,198,512,700,800,1"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/ in every test."""


class FakeNetwork:
    """The units that answer discovery, and which hosts answer cmd?GA."""

    def __init__(self) -> None:
        self.units: list[OxygenDiscovery] = []
        self.ga = GA_GEN3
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

    async def _get(url: str, **kwargs: Any) -> httpx.Response:
        host = url.removeprefix("http://").split("/", 1)[0]
        if host in net.unreachable:
            raise httpx.ConnectError(f"unreachable {host}")
        return httpx.Response(200, text=net.ga, request=httpx.Request("GET", url))

    client = httpx.AsyncClient()
    with (
        patch(
            "custom_components.oxygen_hrv_xair_wifi.discovery._async_scan", new=_scan
        ),
        patch.object(client, "get", _get),
        patch(
            "custom_components.oxygen_hrv_xair_wifi.get_async_client",
            return_value=client,
        ),
        patch(
            "custom_components.oxygen_hrv_xair_wifi.config_flow.get_async_client",
            return_value=client,
        ),
    ):
        yield net
