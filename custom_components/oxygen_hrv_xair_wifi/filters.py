"""Filter types, device codes and replacement intervals.

All filter mapping lives here: the entities and the client only use this module.

The unit counts filter hours and reports three limits in cmd?GA (4464, 2976 and
1488 h). Which limit a filter type gets depends on the user's choice of intervals:
- store (default): the vendor's store (oxygen.lt). M5 every 6 months (4464 h),
  F7 and Carbon every 4 months (2976 h), on both sides.
- app: the vendor app's Filter tab, so the percentages match it. Supply F7 1488 h,
  Carbon and M5 2976 h; exhaust M5 4464 h.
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


class IntervalSource(StrEnum):
    """Where the replacement intervals come from; the value is the option key."""

    STORE = "store"
    APP = "app"


_HOURS_4464 = GaData.filter_class_3_total_hours
_HOURS_2976 = GaData.filter_class_5_total_hours
_HOURS_1488 = GaData.filter_class_7_total_hours

# Store intervals: per filter type, the same on both sides.
_STORE_LIMITS: dict[FilterType, Callable[[GaData], int]] = {
    FilterType.F7: _HOURS_2976,
    FilterType.CARBON: _HOURS_2976,
    FilterType.M5: _HOURS_4464,
}


@dataclass(frozen=True, kw_only=True)
class FilterSide:
    """The supply or exhaust filter: its device codes, GA fields and commands."""

    key: str
    # Device code (GA type field, sr45/sr46 value) -> filter type. Codes the unit
    # may report but that aren't listed here show as unknown.
    codes: dict[int, FilterType]
    # The vendor app's intervals depend on the side (FilterFragment.java).
    app_limits: dict[FilterType, Callable[[GaData], int]]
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
        used = _read(self._hours_used, ga)
        return used if used is not None and used >= 0 else None

    def limit_hours(self, ga: GaData, source: IntervalSource) -> int | None:
        """Hours after which the fitted filter should be replaced."""
        filter_type = self.filter_type(ga)
        if filter_type is None:
            return None
        limits = _STORE_LIMITS if source is IntervalSource.STORE else self.app_limits
        limit = _read(limits[filter_type], ga)
        return limit if limit is not None and limit > 0 else None

    def hours_remaining(self, ga: GaData, source: IntervalSource) -> int | None:
        """Hours left until replacement, never below 0."""
        used, limit = self.hours_used(ga), self.limit_hours(ga, source)
        if used is None or limit is None:
            return None
        return max(limit - used, 0)

    def percent_used(self, ga: GaData, source: IntervalSource) -> int | None:
        """Share of the replacement interval used, from 0 to 100.

        100 only once the filter is due (no hours remaining), so rounding never
        shows 100 early. Not shown above 100: the unit stops counting at 4464 h,
        so past that the number would only reflect the interval, not how overdue
        the filter is.
        """
        used, limit = self.hours_used(ga), self.limit_hours(ga, source)
        if used is None or limit is None:
            return None
        if used >= limit:
            return 100
        return min(round(used * 100 / limit), 99)


def _read(field: Callable[[GaData], int], ga: GaData) -> int | None:
    """Read a GA field, or None if this response lacks it or it isn't a number."""
    try:
        return field(ga)
    except IndexError, ValueError:
        return None


SUPPLY = FilterSide(
    key="supply",
    codes={0: FilterType.F7, 1: FilterType.CARBON, 2: FilterType.M5},
    app_limits={
        FilterType.F7: _HOURS_1488,
        FilterType.CARBON: _HOURS_2976,
        FilterType.M5: _HOURS_2976,
    },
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
    app_limits={FilterType.M5: _HOURS_4464},
    type_command="sr46",
    reset_command="sc70",
    _type_code=GaData.current_output_filter_type,
    _hours_used=GaData.output_filter_hours_used,
)

SIDES = (SUPPLY, EXHAUST)
