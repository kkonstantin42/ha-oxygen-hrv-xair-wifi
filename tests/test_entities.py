"""Entity IDs and names."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.const import ATTR_FRIENDLY_NAME, CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.oxygen_hrv_xair_wifi.const import CONF_MAC, DOMAIN

from .conftest import HOST, REAL_MAC, FakeNetwork
from .test_init import legacy_entry, setup

EXPECTED_NAMES = {
    "climate.oxygen_hrv_xair_wifi": "Oxygen HRV X-Air",
    "fan.oxygen_hrv_xair_wifi": "Oxygen HRV X-Air Ventilation",
    "number.oxygen_hrv_xair_wifi_boost_flow": "Oxygen HRV X-Air Boost flow",
    "number.oxygen_hrv_xair_wifi_boost_time_minutes": "Oxygen HRV X-Air Boost time",
    "switch.oxygen_hrv_xair_wifi_boost_enabled": "Oxygen HRV X-Air Boost",
    # Added later without a preset entity_id: HA derives it from the name.
    **{
        f"{platform}.oxygen_hrv_x_air_{side}_filter_{key}": (
            f"Oxygen HRV X-Air {side.capitalize()} filter {key.replace('_', ' ')}"
        )
        for side in ("supply", "exhaust")
        for platform, key in (
            ("sensor", "used"),
            ("sensor", "hours_used"),
            ("sensor", "hours_remaining"),
            ("sensor", "replacement_interval"),
            ("select", "type"),
        )
    },
    # The reset buttons are disabled by default, so they have no state.
}


def new_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: HOST, CONF_MAC: REAL_MAC},
        unique_id=dr.format_mac(REAL_MAC),
        version=1,
        minor_version=2,
    )
    entry.add_to_hass(hass)
    return entry


@pytest.mark.parametrize(
    "make_entry",
    [pytest.param(new_entry, id="fresh"), pytest.param(legacy_entry, id="upgrade")],
)
async def test_entity_ids_and_names(
    hass: HomeAssistant,
    fake_net: FakeNetwork,
    make_entry: Callable[[HomeAssistant], MockConfigEntry],
) -> None:
    """Entity IDs stay as in older releases; names are the device name plus a short name."""
    fake_net.add()
    await setup(hass, make_entry(hass))

    assert {
        state.entity_id: state.attributes[ATTR_FRIENDLY_NAME]
        for state in hass.states.async_all()
    } == EXPECTED_NAMES
