from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from krm3.timesheet import utils
from krm3.utils import i18n
from ktcalendars import KTDay
from krm3.utils.numbers import safe_dec

if TYPE_CHECKING:
    from collections.abc import Iterable
    from krm3.core.models import Contract, DayEntry, Resource, TaskEntry
    from ktcalendars.types import KTDayType

te_calc_map = {
    'bank_to': 'bank_to',
    'bank_from': 'bank_from',
    'day_shift_hours': 'day_shift',
    'night_shift_hours': 'night_shift',
    'on_call_hours': 'on_call',
    'travel_hours': 'travel',
    'holiday_hours': 'holiday',
    'leave_hours': 'leave',
    'special_leave_reason': 'special_leave_reason',
    'special_leave_hours': 'special_leave_hours',
    'protocol_number': 'protocol_number',
    'rest_hours': 'rest',
    'sick_hours': 'sick',
}


class Krm3Day(KTDay):
    def __init__(self, day: KTDayType = None, **kwargs) -> None:
        self.lang: str = 'IT'
        super().__init__(day, **kwargs)
        self.resource: 'Resource | None' = None
        self.data_due_hours = Decimal(0)
        self.contract: 'Contract | None' = None
        self.holiday: bool = False
        self.time_entries: Iterable[TaskEntry] = []
        self.data_bank = None
        self.data_bank_from = None
        self.data_bank_to = None
        self.data_day_shift = None
        self.data_night_shift = None
        self.data_on_call = None
        self.data_travel = None
        self.data_holiday = None
        self.data_leave = None
        self.data_rest = None
        self.data_sick = None
        self.data_overtime = None
        self.data_meal_voucher = None
        self.data_special_leave_hours = None
        self.data_special_leave_reason = None
        self.data_regular_hours = None
        self.has_data: bool = False

        self.nwd: bool = False
        """`True` if this is a non-working day, `False` otherwise."""

        self.submitted = False
        self.data_protocol_number: str | None = None

    def __repr__(self) -> str:
        return self.date.strftime('K+%Y-%m-%d')

    @property
    def day_of_week_short_i18n(self) -> str:
        return i18n.short_day_of_week(self.date)

    def apply(self, day_entry: DayEntry | None, task_entries: list[TaskEntry]) -> None:
        """Populate report data from the day-level and task-level entries."""
        self.time_entries = task_entries
        self.has_data = day_entry is not None or bool(task_entries)
        if day_entry is None:
            return

        def value_or_none(value: Decimal | int) -> Decimal | int | None:
            return value or None

        due_hours = safe_dec(day_entry.due_hours) or safe_dec(self.data_due_hours)
        worked_hours = sum((safe_dec(entry.total_task_hours) for entry in task_entries), start=Decimal(0))
        bank = safe_dec(day_entry.bank)

        self.data_due_hours = due_hours
        self.data_bank = value_or_none(bank)
        self.data_bank_to = value_or_none(max(bank, Decimal(0)))
        self.data_bank_from = value_or_none(max(-bank, Decimal(0)))
        self.data_day_shift = value_or_none(
            sum((safe_dec(entry.day_shift_hours) for entry in task_entries), start=Decimal(0))
        )
        self.data_night_shift = value_or_none(
            sum((safe_dec(entry.night_shift_hours) for entry in task_entries), start=Decimal(0))
        )
        self.data_on_call = value_or_none(
            sum((safe_dec(entry.on_call_hours) for entry in task_entries), start=Decimal(0))
        )
        self.data_travel = value_or_none(
            sum((safe_dec(entry.travel_hours) for entry in task_entries), start=Decimal(0))
        )
        self.data_holiday = due_hours if day_entry.asked_holiday else None
        self.data_leave = value_or_none(day_entry.leave_hours)
        self.data_special_leave_hours = value_or_none(day_entry.special_leave_hours)
        self.data_special_leave_reason = day_entry.special_leave_reason
        self.data_protocol_number = day_entry.protocol_number
        self.data_rest = value_or_none(day_entry.rest_hours)
        self.data_sick = due_hours if day_entry.is_sick else None
        self.data_overtime = value_or_none(day_entry.overtime_hours)
        self.data_meal_voucher = value_or_none(day_entry.meal_voucher)
        regular_hours = utils.calculate_regular_hours(
            worked_hours=worked_hours,
            bank=bank,
            due_hours=due_hours,
        )
        self.data_regular_hours = value_or_none(regular_hours)


class TimesheetRule:
    @staticmethod
    def calculate(  # noqa: C901,PLR0912
        due_hours: float, meal_voucher_threshold: float | None, time_entries: 'Iterable[DayEntry]'
    ) -> dict:
        """Calculate the time sheet rules for a set of time entries in a given work day.

        NB: time entries must be of same day.
        """
        base: dict[str, Any] = {
            'bank_to': None,
            'bank_from': None,
            'day_shift': None,
            'night_shift': None,
            'on_call': None,
            'holiday': None,
            'travel': None,
            'leave': None,
            'rest': None,
            'sick': None,
            'overtime': None,
            'meal_voucher': None,
            'special_leave_reason': None,
            'special_leave_title': None,
            'special_leave_hours': None,
            'protocol_number': None,
        }
        for te in time_entries:
            for fname, key in te_calc_map.items():
                if val := getattr(te, fname):
                    if fname in ['protocol_number', 'special_leave_reason']:
                        base[key] = val
                    else:
                        base[key] = safe_dec(base[key]) + safe_dec(val)
            if val := base['special_leave_reason']:
                base['special_leave_title'] = val.title
        bank_to = base.pop('bank_to')
        bank_from = base.pop('bank_from')
        if bank_to or bank_from:
            base['bank'] = safe_dec(bank_to) - safe_dec(bank_from)
        else:
            base['bank'] = None

        # here it doesn't matter whether overtime applies or not
        # if there's no overtime, don't show anything regardless
        overtime = utils.overtime(time_entries, safe_dec(due_hours))
        base['overtime'] = overtime if overtime != 0 else None

        worked_hours = safe_dec(utils.worked_hours(time_entries))
        special_hours = safe_dec(utils.special_hours(time_entries))
        # withdrawals from the bank are already in the worked hours, deposits are deducted from them
        bank_deposit = max(safe_dec(base['bank']), Decimal(0))
        if meal_voucher_threshold and meal_voucher_threshold <= worked_hours - bank_deposit:
            base['meal_voucher'] = 1

        regular_hours = safe_dec(utils.regular_hours(time_entries, safe_dec(due_hours)))
        fulfilled_hours = worked_hours + special_hours + safe_dec(base['rest'])
        base['fulfilled'] = fulfilled_hours >= safe_dec(due_hours)

        base['regular_hours'] = regular_hours if regular_hours != Decimal(0) else None
        return base
