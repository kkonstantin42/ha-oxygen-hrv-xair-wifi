"""Discovery protocol tests (no real sockets)."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.oxygen_hrv_xair_wifi import discovery
from custom_components.oxygen_hrv_xair_wifi.const import DOMAIN
from custom_components.oxygen_hrv_xair_wifi.discovery import (
    OxygenDiscovery,
    normalize_mac,
    parse_reply,
)

from .conftest import FakeNetwork


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (
            b"192.168.1.6,C8:C9:A3:85:8B:8B,0.403\r\n",
            OxygenDiscovery("192.168.1.6", "C8:C9:A3:85:8B:8B", "0.403"),
        ),
        (
            b"10.0.0.2,c8:c9:a3:00:00:01,0.2",
            OxygenDiscovery("10.0.0.2", "C8:C9:A3:00:00:01", "0.2"),
        ),
        (b"oxy?", None),  # our own broadcast looping back
        (b"(IP unset),C8:C9:A3:85:8B:8B,0.403\r\n", None),  # access-point mode
        (b"192.168.1.6,not-a-mac,0.403", None),
        (b"192.168.1.6,C8:C9:A3:85:8B:8B", None),
        (b"\xff\xfe", None),
    ],
)
def test_parse_reply(data: bytes, expected: OxygenDiscovery | None) -> None:
    assert parse_reply(data) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("C8:C9:A3:85:8B:8B", "C8:C9:A3:85:8B:8B"),
        (" c8-c9-a3-85-8b-8b ", "C8:C9:A3:85:8B:8B"),
        ("c8c9a3858b8b", "C8:C9:A3:85:8B:8B"),
        ("c8:c9-a3:85:8b:8b", None),  # mixed separators
        ("C8:C9:A3:85:8B", None),
        ("C8:C9:A3:85:8B:8BXX", None),
    ],
)
def test_normalize_mac(value: str, expected: str | None) -> None:
    assert normalize_mac(value) == expected


async def test_port_in_use_returns_nothing(hass: HomeAssistant) -> None:
    """If UDP 9000 can't be bound, discovery finds nothing instead of failing."""
    with patch.object(
        discovery, "_create_socket", side_effect=OSError(98, "Address in use")
    ):
        assert await discovery.async_discover_device(hass, "192.168.1.6") is None


async def test_listener_failure_returns_nothing(hass: HomeAssistant) -> None:
    """A failure after binding (listener setup) is also non-fatal."""

    async def fail(*args, **kwargs):
        raise OSError("no listener")

    with (
        patch.object(discovery, "_create_socket"),
        patch.object(hass.loop, "create_datagram_endpoint", side_effect=fail),
    ):
        assert await discovery.async_discover_device(hass, "192.168.1.6") is None


@pytest.mark.usefixtures("fake_net")
async def test_broadcast_includes_configured_unit_subnet(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """A bridged container's own broadcast addresses don't reach the LAN."""
    MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "192.168.1.6"}).add_to_hass(hass)
    MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "hrv.local"}).add_to_hass(hass)

    await discovery.async_discover_devices(hass)

    [targets] = fake_net.scans
    assert "192.168.1.255" in targets
    assert "255.255.255.255" in targets


async def test_busy_port_warns_once(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """A busy UDP port is reported once as a warning, then only at debug level."""
    with patch.object(
        discovery, "_create_socket", side_effect=OSError("address in use")
    ):
        assert await discovery.async_discover_device(hass, "192.168.1.6") is None
        assert await discovery.async_discover_device(hass, "192.168.1.6") is None

    warnings = [
        r
        for r in caplog.records
        if r.levelname == "WARNING" and "UDP port" in r.message
    ]
    assert len(warnings) == 1
    assert "address in use" in warnings[0].message
