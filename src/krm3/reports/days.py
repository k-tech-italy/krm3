"""The day rules the reports share, as pure functions over contracts and entries.

Where the task and payslip reports still apply different rules (the due hours of an entry without them, the
source of the worked hours, what makes a workday), each report keeps its own, next to its call of these
functions: they are deliberate, so the reports keep producing the same output.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from ktcalendars import KTDay

from krm3.utils.numbers import safe_dec as decimal_or_zero

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Callable, Iterable, Mapping

    from krm3.core.models import Contract, DayEntry, SpecialLeaveReason, TaskEntry


type DefaultScheduleLoader = Callable[[], Mapping[str, Any]]
"""Return the default schedule: called only when a day needs it, since it is read from the configuration."""


def scheduled_hours(contract: Contract | None, day: dt.date, default_schedule: DefaultScheduleLoader) -> Decimal:
    """Return the hours the schedule of `contract`, or the default one, plans for the day of the week."""
    schedule = (contract.working_schedule if contract is not None else None) or default_schedule()
    # schedules are JSON, so hours may be floats: go through `str` to keep e.g. 7.6 exact
    return Decimal(str(schedule[day.strftime('%a').lower()]))


@dataclass(frozen=True)
class ContractDay:
    """A day as the contract covering it plans it, before any entry."""

    date: dt.date
    contract: Contract | None
    is_holiday: bool
    scheduled_hours: Decimal
    """The hours the schedule plans for the day of the week, holiday or not."""

    @property
    def is_workday(self) -> bool:
        return self.contract is not None and not self.is_holiday and self.scheduled_hours > 0

    @property
    def contract_due_hours(self) -> Decimal:
        """The hours due under the contract: none on holidays or without a contract."""
        if self.contract is None or self.is_holiday:
            return Decimal(0)
        return self.scheduled_hours


class ContractHolidays:
    """Whether days are holidays in the calendar of their contract, each contract day looked up once.

    Building the calendar of a contract day is slow: share one instance between the lookups of a report.
    """

    def __init__(self) -> None:
        self._holidays: dict[tuple[int, dt.date], bool] = {}

    def is_holiday(self, contract: Contract, day: dt.date) -> bool:
        """Return whether `day`, within the period of `contract`, is a holiday in its calendar."""
        key = (contract.pk, day)
        if key not in self._holidays:
            self._holidays[key] = contract.get_ktday(day).is_holiday
        return self._holidays[key]


def contract_day(
    contracts: Iterable[Contract],
    day: dt.date,
    *,
    default_schedule: DefaultScheduleLoader,
    fallback_calendar: str | None = None,
    holidays: ContractHolidays | None = None,
) -> ContractDay:
    """Return the day as planned by the contract covering it, if any.

    :param contracts: the resource's contracts, loaded with `base_in__country` for the calendar.
    :param default_schedule: the schedule of contracts without one, and of days without a contract.
    :param fallback_calendar: the calendar deciding the holidays of days without a contract; without it, they
        have none.
    :param holidays: the holiday lookups to share with the other days of a report, if any.
    """
    contract = next((contract for contract in contracts if day in contract.period), None)
    if contract is not None:
        is_holiday = (holidays if holidays is not None else ContractHolidays()).is_holiday(contract, day)
    elif fallback_calendar is not None:
        is_holiday = KTDay(day, cal_country_code=fallback_calendar).is_holiday
    else:
        is_holiday = False
    return ContractDay(day, contract, is_holiday, scheduled_hours(contract, day, default_schedule))


@dataclass(frozen=True)
class Absences:
    """The hours a day entry records away from work."""

    holiday_hours: Decimal = Decimal(0)
    sick_hours: Decimal = Decimal(0)
    leave_hours: Decimal = Decimal(0)
    rest_hours: Decimal = Decimal(0)
    special_leave_hours: Decimal = Decimal(0)
    special_leave_reason: SpecialLeaveReason | None = None
    protocol_number: str | None = None


def absences(entry: DayEntry, due_hours: Decimal) -> Absences:
    """Return the absences of a day entry: a holiday or a sick day counts as the hours due that day."""
    return Absences(
        holiday_hours=due_hours if entry.asked_holiday else Decimal(0),
        sick_hours=due_hours if entry.is_sick else Decimal(0),
        leave_hours=decimal_or_zero(entry.leave_hours),
        rest_hours=decimal_or_zero(entry.rest_hours),
        special_leave_hours=decimal_or_zero(entry.special_leave_hours),
        special_leave_reason=entry.special_leave_reason,
        protocol_number=entry.protocol_number,
    )


@dataclass(frozen=True)
class TaskHours:
    """The hours booked on tasks in a day."""

    day_shift: Decimal = Decimal(0)
    night_shift: Decimal = Decimal(0)
    on_call: Decimal = Decimal(0)
    travel: Decimal = Decimal(0)

    @property
    def worked(self) -> Decimal:
        """The worked hours: on-call hours are not worked."""
        return self.day_shift + self.night_shift + self.travel


def task_hours(task_entries: Iterable[TaskEntry]) -> TaskHours:
    """Return the totals of the task entries of a day."""
    entries = list(task_entries)

    def total(field: str) -> Decimal:
        return sum((decimal_or_zero(getattr(entry, field)) for entry in entries), Decimal(0))

    return TaskHours(
        day_shift=total('day_shift_hours'),
        night_shift=total('night_shift_hours'),
        on_call=total('on_call_hours'),
        travel=total('travel_hours'),
    )
