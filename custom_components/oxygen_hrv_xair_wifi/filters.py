"""Filter types, device codes and replacement intervals.

All filter mapping lives here: the entities and the client only use this module.

The unit counts filter hours and reports three limits in cmd?GA (4464, 2976 and
1488 h). Which limit a filter type gets follows the vendor's store (oxygen.lt):
M5 every 6 months (4464 h), F7 and Carbon every 4 months (2976 h). The vendor app
uses shorter, inconsistent limits for the supply filter.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from .oxygen_ga_parser import GaData


class FilterType(StrEnum):
    """A filter the vendor sells; the value is the select option key."""

    F7 = "f7"
    CARBON = "carbon"
    M5 = "m5"


# Replacement interval per filter type: the GA limit field it uses.
_LIMIT_HOURS: dict[FilterType, Callable[[GaData], int]] = {
    FilterType.F7: GaData.filter_class_5_total_hours,
    FilterType.CARBON: GaData.filter_class_5_total_hours,
    FilterType.M5: GaData.filter_class_3_total_hours,
}


@dataclass(frozen=True, kw_only=True)
class FilterSide:
    """The supply or exhaust filter: its device codes, GA fields and commands."""

    key: str
    # Device code (GA type field, sr45/sr46 value) -> filter type. Codes the unit
    # may report but that aren't listed here show as unknown.
    codes: dict[int, FilterType]
    type_command: str
    reset_command: str
    _type_code: Callable[[GaData], int]
    _hours_used: Callable[[GaData], int]

    def filter_type(self, ga: GaData) -> FilterType | None:
        """The fitted filter type, or None if the unit reports an unknown code."""
        code = _read(self._type_code, ga)
        return None if code is None else self.codes.get(code)

    def code_for(self, filter_type: FilterType) -> int:
        """The device code to send for a filter type."""
        return next(code for code, ft in self.codes.items() if ft == filter_type)

    def hours_used(self, ga: GaData) -> int | None:
        """Hours counted since the last reset (the unit stops counting at 4464)."""
        return _read(self._hours_used, ga)

    def limit_hours(self, ga: GaData) -> int | None:
        """Hours after which the fitted filter should be replaced."""
        filter_type = self.filter_type(ga)
        if filter_type is None:
            return None
        limit = _read(_LIMIT_HOURS[filter_type], ga)
        return limit if limit else None

    def hours_remaining(self, ga: GaData) -> int | None:
        """Hours left until replacement, never below 0."""
        used, limit = self.hours_used(ga), self.limit_hours(ga)
        if used is None or limit is None:
            return None
        return max(limit - used, 0)

    def percent_used(self, ga: GaData) -> int | None:
        """Share of the replacement interval used, capped at 100.

        Not shown above 100: the unit stops counting at 4464 h, so past that the
        number would only reflect the interval, not how overdue the filter is.
        """
        used, limit = self.hours_used(ga), self.limit_hours(ga)
        if used is None or limit is None:
            return None
        return min(round(used * 100 / limit), 100)


def _read(field: Callable[[GaData], int], ga: GaData) -> int | None:
    """Read a GA field, or None if this response lacks it or it isn't a number."""
    try:
        return field(ga)
    except IndexError, ValueError:
        return None


SUPPLY = FilterSide(
    key="supply",
    codes={0: FilterType.F7, 1: FilterType.CARBON, 2: FilterType.M5},
    type_command="sr45",
    reset_command="sc69",
    _type_code=GaData.current_input_filter_type,
    _hours_used=GaData.input_filter_hours_used,
)

# The vendor only sells M5 exhaust filters. Code 1 exists in the firmware, but
# no filter is known for it, so it shows as unknown.
EXHAUST = FilterSide(
    key="exhaust",
    codes={0: FilterType.M5},
    type_command="sr46",
    reset_command="sc70",
    _type_code=GaData.current_output_filter_type,
    _hours_used=GaData.output_filter_hours_used,
)

SIDES = (SUPPLY, EXHAUST)
