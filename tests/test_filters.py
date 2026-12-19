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
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.oxygen_hrv_xair_wifi.const import CONF_FILTER_INTERVALS
from custom_components.oxygen_hrv_xair_wifi.filters import (
    EXHAUST,
    SUPPLY,
    FilterType,
    IntervalSource,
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


STORE, APP = IntervalSource.STORE, IntervalSource.APP


@pytest.mark.parametrize(
    ("code", "filter_type", "source", "limit"),
    [
        # Oxygen store: F7 and Carbon 4 months, M5 6 months.
        (0, FilterType.F7, STORE, 2976),
        (1, FilterType.CARBON, STORE, 2976),
        (2, FilterType.M5, STORE, 4464),
        # Oxygen app (Filter tab): F7 2 months, Carbon and M5 4 months.
        (0, FilterType.F7, APP, 1488),
        (1, FilterType.CARBON, APP, 2976),
        (2, FilterType.M5, APP, 2976),
    ],
)
def test_supply_limits(
    code: int, filter_type: FilterType, source: IntervalSource, limit: int
) -> None:
    data = parse_ga(ga(supply_type=code, supply_used=744))
    assert SUPPLY.filter_type(data) is filter_type
    assert SUPPLY.limit_hours(data, source) == limit
    assert SUPPLY.hours_used(data) == 744
    assert SUPPLY.hours_remaining(data, source) == limit - 744
    assert SUPPLY.percent_used(data, source) == round(744 * 100 / limit)
    assert SUPPLY.code_for(filter_type) == code


@pytest.mark.parametrize("source", list(IntervalSource))
def test_overdue_filter(source: IntervalSource) -> None:
    """Past its interval: 100 % used, 0 hours remaining."""
    data = parse_ga(ga(supply_type=0, supply_used=4464))
    assert SUPPLY.percent_used(data, source) == 100
    assert SUPPLY.hours_remaining(data, source) == 0


@pytest.mark.parametrize("source", list(IntervalSource))
def test_exhaust_m5_and_unknown_code(source: IntervalSource) -> None:
    """Exhaust M5 is 6 months with either source."""
    data = parse_ga(ga(exhaust_type=0, exhaust_used=2232))
    assert EXHAUST.filter_type(data) is FilterType.M5
    assert EXHAUST.limit_hours(data, source) == 4464
    assert EXHAUST.percent_used(data, source) == 50

    data = parse_ga(ga(exhaust_type=1))
    assert EXHAUST.filter_type(data) is None
    assert EXHAUST.limit_hours(data, source) is None
    assert EXHAUST.percent_used(data, source) is None
    assert EXHAUST.hours_remaining(data, source) is None
    assert EXHAUST.hours_used(data) == 4464


def test_short_response_reads_as_unknown() -> None:
    """A reply without the filter fields gives no values instead of an error."""
    data = parse_ga("1,55,20,100,100,1,100,20,30,50,65,60,4464,2976,1488,0,0,50,100")
    assert SUPPLY.filter_type(data) is FilterType.F7
    assert SUPPLY.hours_used(data) is None
    assert SUPPLY.percent_used(data, STORE) is None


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


async def test_options_switch_intervals(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """Configure > Oxygen app intervals: the supply F7 interval becomes 1488 h."""
    fake_net.add()
    entry = new_entry(hass)
    with patch("tests.conftest.GA", ga(supply_type=0, supply_used=744)):
        await setup(hass, entry)
        interval = f"sensor.{ENTITY}_supply_filter_replacement_interval"
        used = f"sensor.{ENTITY}_supply_filter_used"
        assert (hass.states.get(interval).state, hass.states.get(used).state) == (
            "2976",
            "25",
        )

        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["type"] is FlowResultType.FORM
        assert result["data_schema"]({})[CONF_FILTER_INTERVALS] == "store"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_FILTER_INTERVALS: "app"}
        )
        await hass.async_block_till_done()

        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert entry.options == {CONF_FILTER_INTERVALS: "app"}
        assert entry.state is ConfigEntryState.LOADED
        assert (hass.states.get(interval).state, hass.states.get(used).state) == (
            "1488",
            "50",
        )
