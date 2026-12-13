from dataclasses import dataclass
from enum import Enum, IntEnum
import math


class Season(Enum):
	SUMMER = 1
	WINTER = 0


class Generation(IntEnum):
	"""WiFi dongle firmware generation, which decides the cmd?GA layout.

	The vendor app picks the layout by firmware version: <= 0.2 is gen1,
	0.2-0.3 gen2, >= 0.3 gen3, and an unknown version counts as 0.4.
	"""

	GEN1 = 1
	GEN2 = 2
	GEN3 = 3


FIELD_COUNT = {Generation.GEN1: 19, Generation.GEN2: 32, Generation.GEN3: 38}

# GA index of each field per generation (gen1, gen2, gen3); None: not reported.
_INDEX: dict[str, tuple[int | None, int | None, int | None]] = {
	"power_on": (0, 0, 0),
	"flow": (1, 1, 1),
	"target_temperature": (2, 2, 2),
	"input_fan_speed": (None, 3, 3),
	"output_fan_speed": (None, 4, 4),
	"boost_flow": (4, 6, 6),
	"boost_time": (5, 7, 7),
	"boost_enabled": (None, 26, 26),
	"filter_class_3_total_hours": (6, 11, 12),
	"filter_class_5_total_hours": (7, 12, 13),
	"filter_class_7_total_hours": (8, 13, 14),
	"current_input_filter_type": (9, 14, 15),
	"current_output_filter_type": (10, 15, 16),
	"current_indoors_temperature": (14, 27, 32),
	"current_indoors_humidity": (15, 28, 33),
	"input_filter_hours_used": (16, 29, 34),
	"output_filter_hours_used": (17, 30, 35),
	"calendar": (18, 31, 37),
}

# Fields the entities read; a malformed one fails the poll.
_BOOL_FIELDS = ("power_on", "boost_enabled")
_NUMBER_FIELDS = (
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


def generation_from_firmware(firmware: str | None) -> Generation | None:
	"""Generation for a firmware version such as "0.403"; None if unparsable."""
	if not firmware:
		return None
	try:
		version = float(firmware.strip())
	except ValueError:
		return None
	if not math.isfinite(version):
		return None
	if version <= 0.2:
		return Generation.GEN1
	if version < 0.3:
		return Generation.GEN2
	return Generation.GEN3


def generation_from_field_count(field_count: int) -> Generation | None:
	"""Newest generation whose layout fits in field_count; None if too short."""
	for generation in reversed(Generation):
		if field_count >= FIELD_COUNT[generation]:
			return generation
	return None


def _fits(generation: Generation, field_count: int) -> bool:
	"""Whether a response of field_count fields can have the generation's layout."""
	if field_count == FIELD_COUNT[generation]:
		return True
	return field_count > FIELD_COUNT[generation] and field_count not in FIELD_COUNT.values()


def detect_generation(firmware: str | None, field_count: int) -> tuple[Generation, bool]:
	"""Pick the GA layout: the firmware's, unless the field count says otherwise.

	Returns the generation and whether the firmware version disagreed with the
	field count (the field count wins then).
	"""
	from_count = generation_from_field_count(field_count)
	from_firmware = generation_from_firmware(firmware)
	if from_firmware is None:
		return from_count or Generation.GEN3, False
	if from_count is None or _fits(from_firmware, field_count):
		return from_firmware, False
	return from_count, True


@dataclass
class GaData:
	raw_list: list[str]
	generation: Generation
	firmware_mismatch: bool = False

	def validate(self) -> None:
		"""Raise ValueError if the response is truncated or a field the entities read is malformed."""
		expected = FIELD_COUNT[self.generation]
		if len(self.raw_list) < expected:
			raise ValueError(
				f"Expected at least {expected} fields for {self.generation.name},"
				f" got {len(self.raw_list)}"
			)
		for name in _BOOL_FIELDS:
			value = self._field(name)
			if value is not None and value not in ("0", "1"):
				raise ValueError(f"Field {name} is not 0/1: {value!r}")
		for name in _NUMBER_FIELDS:
			value = self._field(name)
			if value is not None:
				int(value)

	def _field(self, name: str) -> str | None:
		ix = _INDEX[name][self.generation - 1]
		if ix is None or ix >= len(self.raw_list):
			return None
		return self.raw_list[ix]

	def _int(self, name: str) -> int | None:
		value = self._field(name)
		return None if value is None else int(value)

	def _tenths(self, name: str) -> float | None:
		value = self._field(name)
		return None if value is None else int(value) / 10

	def power_on(self) -> bool:
		return to_bool(self._field("power_on"))

	def flow(self) -> int:
		return self._int("flow")

	def target_temperature(self) -> int:
		return self._int("target_temperature")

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
	raw_list = data.strip().replace("\r", "").replace("\n", ",").split(",")
	generation, mismatch = detect_generation(firmware, len(raw_list))
	return GaData(raw_list=raw_list, generation=generation, firmware_mismatch=mismatch)


# Gen3 field meanings.
mapping = {
	0: "power_on",
	1: "flow",
	2: "targetTemperature",
	3: "(balancing) input fan speed",
	4: "(balancing) output fan speed",
	5: "unknown1boostRelated",
	6: "boostFlow",
	7: "boostTime",
	8: "unknown8",
	9: "(service) toDiff",
	10: "(service) efficiency",
	11: "(service) defrostTime",
	12: "filterClass3Hours",
	13: "filterClass5Hours",
	14: "filterClass7Hours",
	15: "esamonoFiltroTipasInp",
	16: "esamonoFiltroTipasSal",
	17: "(service) drCrit",
	18: "(service) eafLevel",
	19: "(service) ceTime",
	20: "(service) ceInterval",
	21: "(service) dceEafDiff",
	22: "(service) dceInterval",
	23: "?",
	24: "defrostFlag",
	25: "frostFlag1",
	26: "boostEnabled",
	27: "season or state(?)",
	28: "?",
	29: "unknown3BypassRelated",
	30: "?",
	31: "?",
	32: "currentTemperature",
	33: "currentHumidity",
	34: "supplyFilterHoursUsed",
	35: "exhaustFilterHoursUsed",
	36: "unknown4VersionRelated",
	37: "calendarEnabled",
}
