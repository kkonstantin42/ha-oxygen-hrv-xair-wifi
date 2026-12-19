"""Filter sensors, type selects and reset buttons."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN
from homeassistant.components.button import SERVICE_PRESS
from homeassistant.components.select import (
    ATTR_OPTION,
    ATTR_OPTIONS,
    SERVICE_SELECT_OPTION,
)
from homeassistant.components.select import (
    DOMAIN as SELECT_DOMAIN,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.oxygen_hrv_xair_wifi.filters import (
    EXHAUST,
    SUPPLY,
    FilterType,
)
from custom_components.oxygen_hrv_xair_wifi.oxygen_client import OxygenHrvDevice
from custom_components.oxygen_hrv_xair_wifi.oxygen_ga_parser import parse_ga

from .conftest import FakeNetwork
from .test_entities import new_entry
from .test_init import setup

ENTITY = "oxygen_hrv_x_air"


def ga(
    supply_type: int = 0,
    exhaust_type: int = 0,
    supply_used: int = 1000,
    exhaust_used: int = 4464,
) -> str:
    """A gen3 cmd?GA reply (limits 4464/2976/1488 h) with the given filter fields."""
    return (
        "1,55,20,100,100,1,100,20,30,50,65,60,4464,2976,1488,"
        f"{supply_type},{exhaust_type},50,100,2,120,10,15\n"
        f"0,0,0,0,1,0,0,0,0\n220,504,{supply_used},{exhaust_used},130\n0"
    )


@pytest.mark.parametrize(
    ("code", "filter_type", "limit"),
    [
        (0, FilterType.F7, 2976),
        (1, FilterType.CARBON, 2976),
        (2, FilterType.M5, 4464),
    ],
)
def test_supply_limits_follow_store_intervals(
    code: int, filter_type: FilterType, limit: int
) -> None:
    """F7 and Carbon: 4 months (2976 h); M5: 6 months (4464 h)."""
    data = parse_ga(ga(supply_type=code, supply_used=1488))
    assert SUPPLY.filter_type(data) is filter_type
    assert SUPPLY.limit_hours(data) == limit
    assert SUPPLY.hours_used(data) == 1488
    assert SUPPLY.hours_remaining(data) == limit - 1488
    assert SUPPLY.percent_used(data) == round(1488 * 100 / limit)
    assert SUPPLY.code_for(filter_type) == code


def test_overdue_filter() -> None:
    """Past its interval: 100 % used, 0 hours remaining."""
    data = parse_ga(ga(supply_type=0, supply_used=4464))
    assert SUPPLY.percent_used(data) == 100
    assert SUPPLY.hours_remaining(data) == 0


def test_exhaust_m5_and_unknown_code() -> None:
    data = parse_ga(ga(exhaust_type=0, exhaust_used=2232))
    assert EXHAUST.filter_type(data) is FilterType.M5
    assert EXHAUST.limit_hours(data) == 4464
    assert EXHAUST.percent_used(data) == 50

    data = parse_ga(ga(exhaust_type=1))
    assert EXHAUST.filter_type(data) is None
    assert EXHAUST.limit_hours(data) is None
    assert EXHAUST.percent_used(data) is None
    assert EXHAUST.hours_remaining(data) is None
    assert EXHAUST.hours_used(data) == 4464


def test_short_response_reads_as_unknown() -> None:
    """A reply without the filter fields gives no values instead of an error."""
    data = parse_ga("1,55,20,100,100,1,100,20,30,50,65,60,4464,2976,1488,0,0,50,100")
    assert SUPPLY.filter_type(data) is FilterType.F7
    assert SUPPLY.hours_used(data) is None
    assert SUPPLY.percent_used(data) is None


@pytest.fixture
def sent() -> list[str]:
    """Commands sent to the unit; nothing reaches a real device."""
    commands: list[str] = []

    async def _send(self: OxygenHrvDevice, cmd: str) -> None:
        commands.append(cmd)

    with patch.object(OxygenHrvDevice, "_send", _send):
        yield commands


async def test_entity_states(hass: HomeAssistant, fake_net: FakeNetwork) -> None:
    """The conftest reply: supply F7 and exhaust M5, both counters at 4464 h."""
    fake_net.add()
    await setup(hass, new_entry(hass))

    states = {
        key: hass.states.get(f"sensor.{ENTITY}_{key}").state
        for key in (
            "supply_filter_used",
            "supply_filter_hours_used",
            "supply_filter_hours_remaining",
            "exhaust_filter_used",
            "exhaust_filter_hours_used",
            "exhaust_filter_hours_remaining",
            "supply_filter_replacement_interval",
            "exhaust_filter_replacement_interval",
        )
    }
    assert states == {
        "supply_filter_used": "100",
        "supply_filter_hours_used": "4464",
        "supply_filter_hours_remaining": "0",
        "exhaust_filter_used": "100",
        "exhaust_filter_hours_used": "4464",
        "exhaust_filter_hours_remaining": "0",
        "supply_filter_replacement_interval": "2976",
        "exhaust_filter_replacement_interval": "4464",
    }
    supply = hass.states.get(f"select.{ENTITY}_supply_filter_type")
    assert supply.state == "f7"
    assert supply.attributes[ATTR_OPTIONS] == ["f7", "carbon", "m5"]
    exhaust = hass.states.get(f"select.{ENTITY}_exhaust_filter_type")
    assert exhaust.state == "m5"
    assert exhaust.attributes[ATTR_OPTIONS] == ["m5"]


async def test_select_sends_filter_type(
    hass: HomeAssistant, fake_net: FakeNetwork, sent: list[str]
) -> None:
    fake_net.add()
    await setup(hass, new_entry(hass))

    for entity, option in (("supply", "carbon"), ("supply", "m5"), ("exhaust", "m5")):
        await hass.services.async_call(
            SELECT_DOMAIN,
            SERVICE_SELECT_OPTION,
            {
                ATTR_ENTITY_ID: f"select.{ENTITY}_{entity}_filter_type",
                ATTR_OPTION: option,
            },
            blocking=True,
        )
    assert sent == ["sr45=1", "sr45=2", "sr46=0"]


async def test_reset_buttons(
    hass: HomeAssistant, fake_net: FakeNetwork, sent: list[str]
) -> None:
    """Disabled by default; once enabled, a press resets that side's counter."""
    fake_net.add()
    entry = new_entry(hass)
    await setup(hass, entry)
    ent_reg = er.async_get(hass)
    for side in ("supply", "exhaust"):
        entity_id = f"button.{ENTITY}_reset_{side}_filter"
        assert ent_reg.async_get(entity_id).disabled_by is (
            er.RegistryEntryDisabler.INTEGRATION
        )
        ent_reg.async_update_entity(entity_id, disabled_by=None)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    for side in ("supply", "exhaust"):
        await hass.services.async_call(
            BUTTON_DOMAIN,
            SERVICE_PRESS,
            {ATTR_ENTITY_ID: f"button.{ENTITY}_reset_{side}_filter"},
            blocking=True,
        )
    assert sent == ["sc69=1", "sc70=1"]


async def test_unknown_exhaust_code_shows_unknown(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    fake_net.add()
    with patch("tests.conftest.GA", ga(exhaust_type=1)):
        await setup(hass, new_entry(hass))

    assert (
        hass.states.get(f"select.{ENTITY}_exhaust_filter_type").state == STATE_UNKNOWN
    )
    for key in ("used", "hours_remaining", "replacement_interval"):
        assert (
            hass.states.get(f"sensor.{ENTITY}_exhaust_filter_{key}").state
            == STATE_UNKNOWN
        )
    assert hass.states.get(f"sensor.{ENTITY}_exhaust_filter_hours_used").state == "4464"
