"""Entity IDs, names and states."""

from __future__ import annotations

from collections.abc import Callable
from unittest.mock import patch

from homeassistant.components.climate import ATTR_CURRENT_TEMPERATURE
from homeassistant.components.fan import ATTR_PERCENTAGE
from homeassistant.const import ATTR_FRIENDLY_NAME, CONF_HOST, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.oxygen_hrv_xair_wifi.const import CONF_FIRMWARE, CONF_MAC, DOMAIN
from custom_components.oxygen_hrv_xair_wifi.oxygen_ga_parser import GaData

from .conftest import GA_GEN1, GA_GEN2, GA_GEN3, HOST, REAL_MAC, FakeNetwork
from .test_init import legacy_entry, setup

CLIMATE = "climate.oxygen_hrv_xair_wifi"
FAN = "fan.oxygen_hrv_xair_wifi"
BOOST_FLOW = "number.oxygen_hrv_xair_wifi_boost_flow"
BOOST_TIME = "number.oxygen_hrv_xair_wifi_boost_time_minutes"
BOOST_ENABLED = "switch.oxygen_hrv_xair_wifi_boost_enabled"

EXPECTED_NAMES = {
    CLIMATE: "Oxygen HRV X-Air",
    FAN: "Oxygen HRV X-Air Ventilation",
    BOOST_FLOW: "Oxygen HRV X-Air Boost flow",
    BOOST_TIME: "Oxygen HRV X-Air Boost time",
    BOOST_ENABLED: "Oxygen HRV X-Air Boost",
}


def new_entry(hass: HomeAssistant, firmware: str = "0.403") -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: HOST, CONF_MAC: REAL_MAC, CONF_FIRMWARE: firmware},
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


@pytest.mark.parametrize(
    ("ga", "firmware", "expected"),
    [
        pytest.param(
            GA_GEN1, "0.2", (19.8, 45, "90", "20.0", STATE_UNKNOWN), id="gen1"
        ),
        pytest.param(GA_GEN2, "0.25", (21.5, 60, "80", "25.0", "on"), id="gen2"),
        pytest.param(
            GA_GEN3, "0.403", (22.4, 55, "100", "20.0", "off"), id="gen3"
        ),
    ],
)
async def test_entities_per_generation(
    hass: HomeAssistant,
    fake_net: FakeNetwork,
    ga: str,
    firmware: str,
    expected: tuple[float, int, str, str, str],
) -> None:
    """Every platform loads; a field the generation lacks shows as unknown."""
    fake_net.ga = ga
    await setup(hass, new_entry(hass, firmware))

    assert (
        hass.states.get(CLIMATE).attributes[ATTR_CURRENT_TEMPERATURE],
        hass.states.get(FAN).attributes[ATTR_PERCENTAGE],
        hass.states.get(BOOST_FLOW).state,
        hass.states.get(BOOST_TIME).state,
        hass.states.get(BOOST_ENABLED).state,
    ) == expected


@pytest.mark.usefixtures("fake_net")
async def test_entities_with_every_optional_field_missing(hass: HomeAssistant) -> None:
    """None from any optional accessor shows as unknown instead of failing."""
    with (
        patch.object(GaData, "current_indoors_temperature", return_value=None),
        patch.object(GaData, "boost_flow", return_value=None),
        patch.object(GaData, "boost_time", return_value=None),
        patch.object(GaData, "boost_enabled", return_value=None),
    ):
        await setup(hass, new_entry(hass))

    assert hass.states.get(CLIMATE).attributes[ATTR_CURRENT_TEMPERATURE] is None
    assert [
        hass.states.get(entity_id).state
        for entity_id in (BOOST_FLOW, BOOST_TIME, BOOST_ENABLED)
    ] == [STATE_UNKNOWN] * 3
