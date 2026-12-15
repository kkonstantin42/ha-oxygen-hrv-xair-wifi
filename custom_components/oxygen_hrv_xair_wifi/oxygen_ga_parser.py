from dataclasses import dataclass
from enum import IntEnum
import math


class Generation(IntEnum):
	"""WiFi dongle firmware generation, which decides the cmd?GA layout."""

	GEN1 = 1
	GEN2 = 2
	GEN3 = 3


# Fewest fields each layout has: one past the highest index the vendor app reads.
FIELD_COUNT = {Generation.GEN1: 19, Generation.GEN2: 32, Generation.GEN3: 38}

GEN1, GEN2, GEN3 = Generation

# GA index of each field per generation; a generation missing from a row
# does not report that field.
_INDEX: dict[str, dict[Generation, int]] = {
	"power_on": {GEN1: 0, GEN2: 0, GEN3: 0},
	"flow": {GEN1: 1, GEN2: 1, GEN3: 1},
	"target_temperature": {GEN1: 2, GEN2: 2, GEN3: 2},
	"input_fan_speed": {GEN2: 3, GEN3: 3},
	"output_fan_speed": {GEN2: 4, GEN3: 4},
	"boost_flow": {GEN1: 4, GEN2: 6, GEN3: 6},
	"boost_time": {GEN1: 5, GEN2: 7, GEN3: 7},
	"boost_enabled": {GEN2: 26, GEN3: 26},
	"filter_class_3_total_hours": {GEN1: 6, GEN2: 11, GEN3: 12},
	"filter_class_5_total_hours": {GEN1: 7, GEN2: 12, GEN3: 13},
	"filter_class_7_total_hours": {GEN1: 8, GEN2: 13, GEN3: 14},
	"current_input_filter_type": {GEN1: 9, GEN2: 14, GEN3: 15},
	"current_output_filter_type": {GEN1: 10, GEN2: 15, GEN3: 16},
	"current_indoors_temperature": {GEN1: 14, GEN2: 27, GEN3: 32},
	"current_indoors_humidity": {GEN1: 15, GEN2: 28, GEN3: 33},
	"input_filter_hours_used": {GEN1: 16, GEN2: 29, GEN3: 34},
	"output_filter_hours_used": {GEN1: 17, GEN2: 30, GEN3: 35},
	"calendar": {GEN1: 18, GEN2: 31, GEN3: 37},
}

# Fields the entities read; a malformed one fails the poll.
_BOOL_FIELDS = ("power_on", "boost_enabled")
_INT_FIELDS = (
	"flow",
	"target_temperature",
	"boost_flow",
	"boost_time",
	"current_indoors_temperature",
)


def to_bool(val: str | None) -> bool | None:
	match val:
		case None | '':
			return None
		case '0':
			return False
		case '1':
			return True
		case _:
			raise ValueError('Unknown boolean value: ' + val)


def generation_for_firmware(firmware: str | None) -> Generation:
	"""GA layout for a firmware version such as "0.403", as the vendor app picks it.

	<= 0.2 is gen1 and below 0.3 gen2; anything else, including a missing or
	unparsable version, is gen3 (the app assumes 0.4).
	"""
	try:
		version = float(firmware)
	except TypeError, ValueError:
		return GEN3
	if not math.isfinite(version):
		return GEN3
	if version <= 0.2:
		return GEN1
	if version < 0.3:
		return GEN2
	return GEN3


@dataclass
class GaData:
	raw_list: list[str]
	generation: Generation
	firmware: str | None = None

	def validate(self) -> None:
		"""Raise ValueError if the response is truncated or a field the entities read is malformed."""
		expected = FIELD_COUNT[self.generation]
		if len(self.raw_list) < expected:
			firmware = f"firmware {self.firmware}" if self.firmware else "unknown firmware"
			raise ValueError(
				f"{self.generation.name} layout ({firmware}) needs at least"
				f" {expected} fields, got {len(self.raw_list)}"
			)
		for name in _BOOL_FIELDS:
			value = self._field(name)
			if value is not None and value not in ("0", "1"):
				raise ValueError(f"Field {name} is not 0/1: {value!r}")
		for name in _INT_FIELDS:
			value = self._field(name)
			if value is not None:
				int(value)

	def _field(self, name: str) -> str | None:
		ix = _INDEX[name].get(self.generation)
		if ix is None or ix >= len(self.raw_list):
			return None
		return self.raw_list[ix]

	def _required(self, name: str) -> str:
		"""A field every generation reports; validate() guarantees it is there."""
		return self.raw_list[_INDEX[name][self.generation]]

	def _int(self, name: str) -> int | None:
		value = self._field(name)
		return None if value is None else int(value)

	def _tenths(self, name: str) -> float | None:
		value = self._field(name)
		return None if value is None else int(value) / 10

	def power_on(self) -> bool:
		return self._required("power_on") == "1"

	def flow(self) -> int:
		return int(self._required("flow"))

	def target_temperature(self) -> int:
		return int(self._required("target_temperature"))

	def current_indoors_temperature(self) -> float | None:
		return self._tenths("current_indoors_temperature")

	def current_indoors_humidity(self) -> float | None:
		return self._tenths("current_indoors_humidity")

	def input_fan_speed(self) -> int | None:
		return self._int("input_fan_speed")

	def output_fan_speed(self) -> int | None:
		return self._int("output_fan_speed")

	def boost_flow(self) -> int | None:
		return self._int("boost_flow")

	def boost_time(self) -> int | None:
		return self._int("boost_time")

	def boost_enabled(self) -> bool | None:
		return to_bool(self._field("boost_enabled"))

	def filter_class_3_total_hours(self) -> int | None:
		return self._int("filter_class_3_total_hours")

	def filter_class_5_total_hours(self) -> int | None:
		return self._int("filter_class_5_total_hours")

	def filter_class_7_total_hours(self) -> int | None:
		return self._int("filter_class_7_total_hours")

	def current_input_filter_type(self) -> int | None:
		return self._int("current_input_filter_type")

	def current_output_filter_type(self) -> int | None:
		return self._int("current_output_filter_type")

	def input_filter_hours_used(self) -> int | None:
		return self._int("input_filter_hours_used")

	def output_filter_hours_used(self) -> int | None:
		return self._int("output_filter_hours_used")

	def calendar(self) -> int | None:
		return self._int("calendar")


def parse_ga(data: str, firmware: str | None = None) -> GaData:
	"""Parse a cmd?GA response; firmware is the dongle's version from discovery."""
	raw_list = [field.strip() for field in data.strip().replace("\n", ",").split(",")]
	return GaData(
		raw_list=raw_list,
		generation=generation_for_firmware(firmware),
		firmware=firmware,
	)
