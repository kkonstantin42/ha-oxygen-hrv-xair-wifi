"""cmd?GA parsing for each dongle firmware generation."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.oxygen_hrv_xair_wifi.oxygen_client import (
    CannotConnect,
    OxygenHrvDevice,
)
from custom_components.oxygen_hrv_xair_wifi.oxygen_ga_parser import (
    Generation,
    detect_generation,
    parse_ga,
)

from .conftest import GA_GEN1, GA_GEN2, GA_GEN3

EXPECTED = {
    Generation.GEN1: {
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
    },
    Generation.GEN2: {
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
    },
    Generation.GEN3: {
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
    },
}


@pytest.mark.parametrize(
    ("ga", "firmware", "generation"),
    [
        pytest.param(GA_GEN1, "0.2", Generation.GEN1, id="gen1"),
        pytest.param(GA_GEN1, None, Generation.GEN1, id="gen1-no-firmware"),
        pytest.param(GA_GEN2, "0.25", Generation.GEN2, id="gen2"),
        pytest.param(GA_GEN2, None, Generation.GEN2, id="gen2-no-firmware"),
        pytest.param(GA_GEN3, "0.403", Generation.GEN3, id="gen3"),
        pytest.param(GA_GEN3, None, Generation.GEN3, id="gen3-no-firmware"),
        pytest.param(GA_GEN3 + "\r\n", "0.403", Generation.GEN3, id="trailing-newline"),
    ],
)
def test_parse_each_generation(
    ga: str, firmware: str | None, generation: Generation
) -> None:
    """Every accessor reads its generation's index, or None where it has none."""
    data = parse_ga(ga, firmware)
    data.validate()

    assert data.generation is generation
    assert not data.firmware_mismatch
    assert {name: getattr(data, name)() for name in EXPECTED[generation]} == (
        EXPECTED[generation]
    )


@pytest.mark.parametrize(
    ("firmware", "field_count", "generation", "mismatch"),
    [
        pytest.param("0.1", 19, Generation.GEN1, False, id="0.1"),
        pytest.param("0.2", 19, Generation.GEN1, False, id="0.2-is-gen1"),
        pytest.param("0.201", 32, Generation.GEN2, False, id="0.201"),
        pytest.param("0.299", 32, Generation.GEN2, False, id="0.299"),
        pytest.param("0.3", 38, Generation.GEN3, False, id="0.3"),
        pytest.param(" 0.403 ", 38, Generation.GEN3, False, id="whitespace"),
        pytest.param("0.403", 40, Generation.GEN3, False, id="extra-fields"),
        pytest.param("0.25", 35, Generation.GEN2, False, id="odd-count-fits"),
        pytest.param(None, 19, Generation.GEN1, False, id="count-19"),
        pytest.param("", 32, Generation.GEN2, False, id="count-32"),
        pytest.param("N/A", 38, Generation.GEN3, False, id="count-38"),
        pytest.param("nan", 32, Generation.GEN2, False, id="count-nan"),
        pytest.param(None, 10, Generation.GEN3, False, id="too-short-default"),
        pytest.param("0.2", 32, Generation.GEN2, True, id="gen1-firmware-32"),
        pytest.param("0.403", 32, Generation.GEN2, True, id="gen3-firmware-32"),
        pytest.param("0.403", 19, Generation.GEN1, True, id="gen3-firmware-19"),
        pytest.param("0.1", 38, Generation.GEN3, True, id="gen1-firmware-38"),
    ],
)
def test_detect_generation(
    firmware: str | None, field_count: int, generation: Generation, mismatch: bool
) -> None:
    """Firmware decides like the vendor app; the field count overrides it."""
    assert detect_generation(firmware, field_count) == (generation, mismatch)


@pytest.mark.parametrize(
    ("ga", "firmware"),
    [
        pytest.param("1,55,23", None, id="truncated"),
        pytest.param(GA_GEN1[:-2], "0.2", id="truncated-gen1"),
        pytest.param("2" + GA_GEN3[1:], None, id="power-not-bool"),
        pytest.param("1,x" + GA_GEN3[4:], None, id="flow-not-int"),
        pytest.param(GA_GEN2.replace(",1,215,", ",7,215,"), None, id="boost-not-bool"),
    ],
)
def test_validate_rejects(ga: str, firmware: str | None) -> None:
    """Truncated or malformed responses fail validation."""
    with pytest.raises(ValueError):
        parse_ga(ga, firmware).validate()


def _device(ga: str, firmware: str | None) -> OxygenHrvDevice:
    response = MagicMock(text=ga)
    client = MagicMock(get=AsyncMock(return_value=response))
    return OxygenHrvDevice("192.168.1.6", client, firmware=firmware)


async def test_fetch_state_uses_firmware() -> None:
    """The device parses with its firmware version."""
    device = _device(GA_GEN2, "0.25")
    await device.fetch_state()
    assert device.ga_data.generation is Generation.GEN2
    assert device.ga_data.current_indoors_temperature() == 21.5


async def test_fetch_state_mismatch_logged_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A firmware version that disagrees with the field count is logged once."""
    device = _device(GA_GEN2, "0.403")
    with caplog.at_level(logging.WARNING):
        await device.fetch_state()
        await device.fetch_state()
    assert device.ga_data.generation is Generation.GEN2
    assert caplog.text.count("reports firmware 0.403 but its status has 32") == 1


async def test_fetch_state_short_response() -> None:
    """A response too short for any generation fails the poll."""
    device = _device("1,55,23", "0.403")
    with pytest.raises(CannotConnect):
        await device.fetch_state()
    assert not device.device_connected
