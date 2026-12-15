"""cmd?GA parsing for each dongle firmware generation."""

from __future__ import annotations

import re
from typing import Any

import httpx
import pytest

from custom_components.oxygen_hrv_xair_wifi.oxygen_client import (
    CannotConnect,
    OxygenHrvDevice,
)
from custom_components.oxygen_hrv_xair_wifi.oxygen_ga_parser import (
    Generation,
    generation_for_firmware,
    parse_ga,
)

from .conftest import GA_GEN1, GA_GEN2, GA_GEN3, HOST

EXPECTED_GEN1: dict[str, Any] = {
    "power_on": True,
    "flow": 45,
    "target_temperature": 20,
    "current_indoors_temperature": 19.8,
    "current_indoors_humidity": 51.2,
    "input_fan_speed": None,
    "output_fan_speed": None,
    "boost_flow": 90,
    "boost_time": 20,
    "boost_enabled": None,
    "filter_class_3_total_hours": 4464,
    "filter_class_5_total_hours": 2976,
    "filter_class_7_total_hours": 1488,
    "current_input_filter_type": 1,
    "current_output_filter_type": 0,
    "input_filter_hours_used": 700,
    "output_filter_hours_used": 800,
    "calendar": 1,
}
EXPECTED_GEN2: dict[str, Any] = {
    "power_on": True,
    "flow": 60,
    "target_temperature": 21,
    "current_indoors_temperature": 21.5,
    "current_indoors_humidity": 45.5,
    "input_fan_speed": 90,
    "output_fan_speed": 85,
    "boost_flow": 80,
    "boost_time": 25,
    "boost_enabled": True,
    "filter_class_3_total_hours": 4464,
    "filter_class_5_total_hours": 2976,
    "filter_class_7_total_hours": 1488,
    "current_input_filter_type": 1,
    "current_output_filter_type": 0,
    "input_filter_hours_used": 1200,
    "output_filter_hours_used": 1300,
    "calendar": 0,
}
EXPECTED_GEN3: dict[str, Any] = {
    "power_on": True,
    "flow": 55,
    "target_temperature": 23,
    "current_indoors_temperature": 22.4,
    "current_indoors_humidity": 47.0,
    "input_fan_speed": 100,
    "output_fan_speed": 100,
    "boost_flow": 100,
    "boost_time": 20,
    "boost_enabled": False,
    "filter_class_3_total_hours": 4464,
    "filter_class_5_total_hours": 2976,
    "filter_class_7_total_hours": 1488,
    "current_input_filter_type": 0,
    "current_output_filter_type": 0,
    "input_filter_hours_used": 4464,
    "output_filter_hours_used": 4464,
    "calendar": 0,
}


def with_field(ga: str, ix: int, value: str) -> str:
    """The response with field ix replaced."""
    fields = ga.replace("\n", ",").split(",")
    assert ix < len(fields)
    fields[ix] = value
    return ",".join(fields)


def first_fields(ga: str, count: int) -> str:
    """The response cut off after count fields."""
    return ",".join(ga.replace("\n", ",").split(",")[:count])


@pytest.mark.parametrize(
    ("ga", "firmware", "generation", "expected"),
    [
        pytest.param(GA_GEN1, "0.2", Generation.GEN1, EXPECTED_GEN1, id="gen1"),
        pytest.param(GA_GEN2, "0.25", Generation.GEN2, EXPECTED_GEN2, id="gen2"),
        pytest.param(GA_GEN3, "0.403", Generation.GEN3, EXPECTED_GEN3, id="gen3"),
        pytest.param(
            GA_GEN3, None, Generation.GEN3, EXPECTED_GEN3, id="gen3-no-firmware"
        ),
        pytest.param(
            GA_GEN2 + ",7,8,9,10,11,12",
            "0.25",
            Generation.GEN2,
            EXPECTED_GEN2,
            id="extra-fields-ignored",
        ),
        pytest.param(
            GA_GEN3.replace("\n", "\r\n") + "\r\n",
            "0.403",
            Generation.GEN3,
            EXPECTED_GEN3,
            id="crlf",
        ),
        pytest.param(
            GA_GEN3.replace(",", " , "),
            "0.403",
            Generation.GEN3,
            EXPECTED_GEN3,
            id="spaces",
        ),
    ],
)
def test_parse_each_generation(
    ga: str, firmware: str | None, generation: Generation, expected: dict[str, Any]
) -> None:
    """Every accessor reads its generation's index, or None where it has none."""
    data = parse_ga(ga, firmware)
    data.validate()

    assert data.generation is generation
    assert {name: getattr(data, name)() for name in expected} == expected


@pytest.mark.parametrize(
    ("firmware", "generation"),
    [
        pytest.param("0.1", Generation.GEN1, id="0.1"),
        pytest.param("0.2", Generation.GEN1, id="0.2-is-gen1"),
        pytest.param("0.201", Generation.GEN2, id="0.201"),
        pytest.param("0.299", Generation.GEN2, id="0.299"),
        pytest.param("0.3", Generation.GEN3, id="0.3"),
        pytest.param(" 0.403 ", Generation.GEN3, id="whitespace"),
        pytest.param(None, Generation.GEN3, id="missing"),
        pytest.param("", Generation.GEN3, id="empty"),
        pytest.param("N/A", Generation.GEN3, id="not-a-number"),
        pytest.param("nan", Generation.GEN3, id="nan"),
        pytest.param("-inf", Generation.GEN3, id="infinite"),
    ],
)
def test_generation_for_firmware(firmware: str | None, generation: Generation) -> None:
    """Versions map to layouts as in the vendor app, which assumes 0.4 if unknown."""
    assert generation_for_firmware(firmware) is generation


@pytest.mark.parametrize(
    ("ga", "firmware", "message"),
    [
        pytest.param(
            first_fields(GA_GEN3, 32),
            "0.403",
            "GEN3 layout (firmware 0.403) needs at least 38 fields, got 32",
            id="gen3-cut-to-gen2-length",
        ),
        pytest.param(
            first_fields(GA_GEN3, 25),
            "0.403",
            "needs at least 38 fields, got 25",
            id="gen3-cut-off",
        ),
        pytest.param(
            first_fields(GA_GEN2, 31),
            "0.25",
            "GEN2 layout (firmware 0.25) needs at least 32 fields, got 31",
            id="gen2-cut-off",
        ),
        pytest.param(
            first_fields(GA_GEN1, 18),
            "0.2",
            "GEN1 layout (firmware 0.2) needs at least 19 fields, got 18",
            id="gen1-cut-off",
        ),
        pytest.param(
            GA_GEN2,
            None,
            "GEN3 layout (unknown firmware) needs at least 38 fields, got 32",
            id="no-firmware-is-gen3",
        ),
        pytest.param(with_field(GA_GEN3, 0, "2"), None, "power_on", id="power"),
        pytest.param(with_field(GA_GEN3, 1, "x"), None, "invalid literal", id="flow"),
        pytest.param(
            with_field(GA_GEN2, 26, "7"), "0.25", "boost_enabled", id="boost-enabled"
        ),
    ],
)
def test_validate_rejects(ga: str, firmware: str | None, message: str) -> None:
    """Responses too short for the firmware's layout, or malformed, fail validation."""
    with pytest.raises(ValueError, match=re.escape(message)):
        parse_ga(ga, firmware).validate()


def device_answering(ga: str, firmware: str | None) -> OxygenHrvDevice:
    async def _get(url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(200, text=ga, request=httpx.Request("GET", url))

    client = httpx.AsyncClient()
    client.get = _get
    return OxygenHrvDevice(HOST, client, firmware=firmware)


async def test_fetch_state_uses_firmware() -> None:
    """The device parses with its firmware version."""
    device = device_answering(GA_GEN2, "0.25")
    await device.fetch_state()

    assert device.device_connected
    assert device.ga_data.generation is Generation.GEN2
    assert device.ga_data.current_indoors_temperature() == 21.5


async def test_fetch_state_short_response() -> None:
    """A response too short for the firmware's layout fails the poll, with the reason."""
    device = device_answering(first_fields(GA_GEN3, 32), "0.403")

    with pytest.raises(CannotConnect, match="needs at least 38 fields, got 32"):
        await device.fetch_state()
    assert not device.device_connected
    assert device.ga_data is None
