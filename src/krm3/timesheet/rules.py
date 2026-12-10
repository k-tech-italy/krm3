from __future__ import annotations

import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from krm3.timesheet import utils
from krm3.utils import i18n
from ktcalendars import KTDay
from krm3.utils.numbers import safe_dec

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping
    from krm3.core.models import Contract, DayEntry, Resource, SpecialLeaveReason, TaskEntry, TimesheetSubmission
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


_decimal_value = lambda value: Decimal(str(value or 0))


def snapshot_special_leave_reason_ids(submission: TimesheetSubmission) -> set[int]:
    """Return the ids of the special leave reasons referenced by a submission's snapshot, in either format."""
    timesheet_data = submission.timesheet or {}
    entries = timesheet_data.get('day_entries', timesheet_data.get('time_entries', []))
    return {entry['special_leave_reason'] for entry in entries if entry.get('special_leave_reason') is not None}


def _total(field: str, day_entries: list[dict]) -> Decimal:
    return sum((_decimal_value(entry.get(field)) for entry in day_entries), start=Decimal(0))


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

    @classmethod
    def from_submission(
        cls,
        submission: TimesheetSubmission,
        *,
        contracts: Iterable[Contract] | None = None,
        special_leave_reasons: Mapping[int, SpecialLeaveReason] | None = None,
    ) -> Iterator:
        """Convert the timesheet data from a `TimesheetSubmission`.

        :param submission: the `TimesheetSubmission` to convert
        :param contracts: the resource's contracts ordered by period, when the caller has already loaded them
            (ideally with `base_in__country`), so they are not queried again. Days not covered by any of them
            are treated as having no contract; contracts referenced by the submission's day entries but missing
            from the list are fetched.
        :param special_leave_reasons: special leave reasons by id, when the caller has already loaded them (see
            `snapshot_special_leave_reason_ids`); referenced reasons missing from the mapping are fetched.
        :return: a lazy sequence of `Krm3Day`s covering the submission's time period
        """
        from krm3.core.models import Contract, DayEntry, SpecialLeaveReason, TaskEntry  # noqa: PLC0415

        if contracts is None:
            contracts = (
                Contract.objects.filter(resource=submission.resource, period__overlap=submission.period)
                # `Contract.calendar_code` reads the city and country of every contract
                .select_related('base_in__country')
                .order_by('period')
            )
        contracts = list(contracts)
        # referenced reasons missing from the mapping are fetched: no query when none is missing
        special_leave_reasons = dict(special_leave_reasons or {})
        special_leave_reasons |= SpecialLeaveReason.objects.in_bulk(
            snapshot_special_leave_reason_ids(submission) - special_leave_reasons.keys()
        )

        timesheet_data = submission.timesheet or {}
        if 'day_entries' not in timesheet_data:
            yield from cls._from_legacy_submission(submission, contracts, special_leave_reasons)
            return

        serialized_day_entries = timesheet_data.get('day_entries', [])
        serialized_task_entries = timesheet_data.get('task_entries', [])
        serialized_days = timesheet_data.get('days', [])
        schedule = timesheet_data.get('schedule', {})

        contracts_by_id = {contract.pk: contract for contract in contracts}
        # fetch referenced contracts missing from the list (no query when none is missing), only among the
        # resource's own contracts: a snapshot pointing elsewhere is corrupt and must still fail
        contracts_by_id |= (
            Contract.objects.filter(resource=submission.resource)
            .select_related('base_in__country')
            .in_bulk({entry_data['contract'] for entry_data in serialized_day_entries} - contracts_by_id.keys())
        )
        day_entries_by_id: dict[int, DayEntry] = {}
        day_entries_by_date: dict[datetime.date, DayEntry] = {}
        for entry_data in serialized_day_entries:
            entry_date = datetime.date.fromisoformat(entry_data['day'])
            day_entry = DayEntry(
                id=entry_data['id'],
                day=entry_date,
                resource=submission.resource,
                contract=contracts_by_id[entry_data['contract']],
                bank=_decimal_value(entry_data.get('bank')),
                due_hours=_decimal_value(entry_data.get('due_hours')),
                travel_hours=_decimal_value(entry_data.get('travel_hours')),
                day_hours=_decimal_value(entry_data.get('day_hours')),
                night_hours=_decimal_value(entry_data.get('night_hours')),
                on_call_hours=_decimal_value(entry_data.get('on_call_hours')),
                is_holiday=bool(entry_data.get('is_holiday')),
                asked_holiday=bool(entry_data.get('asked_holiday')),
                leave_hours=_decimal_value(entry_data.get('leave_hours')),
                special_leave_hours=_decimal_value(entry_data.get('special_leave_hours')),
                special_leave_reason=special_leave_reasons.get(entry_data.get('special_leave_reason')),
                protocol_number=entry_data.get('protocol_number'),
                is_sick=bool(entry_data.get('is_sick')),
                rest_hours=_decimal_value(entry_data.get('rest_hours')),
                overtime_hours=_decimal_value(entry_data.get('overtime_hours')),
                meal_voucher_threshold=int(entry_data.get('meal_voucher_threshold') or 0),
            )
            day_entries_by_id[entry_data['id']] = day_entry
            day_entries_by_date[entry_date] = day_entry

        task_entries_by_day_entry_id: dict[int, list[TaskEntry]] = {}
        for entry_data in serialized_task_entries:
            day_entry_id = entry_data['day_entry']
            day_entry = day_entries_by_id.get(day_entry_id)
            if day_entry is None:
                continue
            task_entry = TaskEntry(
                id=entry_data['id'],
                day_entry=day_entry,
                task_id=entry_data['task'],
                day_shift_hours=_decimal_value(entry_data.get('day_shift_hours')),
                night_shift_hours=_decimal_value(entry_data.get('night_shift_hours')),
                on_call_hours=_decimal_value(entry_data.get('on_call_hours')),
                travel_hours=_decimal_value(entry_data.get('travel_hours')),
                comment=entry_data.get('comment'),
                metadata=entry_data.get('metadata'),
            )
            task_entries_by_day_entry_id.setdefault(day_entry_id, []).append(task_entry)

        for serialized_day in serialized_days:
            day_date = datetime.date.fromisoformat(serialized_day)
            day_entry = day_entries_by_date.get(day_date)
            contract = (
                day_entry.contract
                if day_entry is not None
                else next((candidate for candidate in contracts if day_date in candidate.period), None)
            )
            contract_day = contract.get_ktday(day_date, silent=True) if contract is not None else None

            day = cls(day=day_date)
            day.submitted = True
            day.resource = submission.resource
            day.contract = contract
            day.holiday = (
                day_entry.is_holiday if day_entry is not None else bool(contract_day and contract_day.is_holiday)
            )
            day.data_due_hours = (
                day_entry.due_hours if day_entry is not None else _decimal_value(schedule.get(serialized_day))
            )
            day.nwd = contract is None or day.holiday or day.data_due_hours == 0
            task_entries = task_entries_by_day_entry_id.get(day_entry.pk, []) if day_entry is not None else []
            day.apply(day_entry, task_entries)
            yield day

    @classmethod
    def _from_legacy_submission(
        cls,
        submission: TimesheetSubmission,
        contracts: list[Contract],
        special_leave_reasons: Mapping[int, SpecialLeaveReason],
    ) -> Iterator:
        """Convert a submission saved before DayEntry and TaskEntry were introduced."""
        timesheet_data = submission.timesheet or {}
        serialized_days = timesheet_data.get('days', {})
        serialized_entries = timesheet_data.get('time_entries', [])
        schedule = timesheet_data.get('schedule', {})

        entries_by_date: dict[str, list[dict]] = {}
        for entry_data in serialized_entries:
            entries_by_date.setdefault(entry_data['date'], []).append(entry_data)

        for serialized_day, day_data in serialized_days.items():
            day_date = datetime.date.fromisoformat(serialized_day)
            contract = next((candidate for candidate in contracts if day_date in candidate.period), None)
            day_entries = entries_by_date.get(serialized_day, [])

            bank_to = _total('bank_to', day_entries)
            bank_from = _total('bank_from', day_entries)
            bank = bank_to - bank_from
            due_hours = _decimal_value(schedule.get(serialized_day))
            task_hours = (
                _total('day_shift_hours', day_entries)
                + _total('night_shift_hours', day_entries)
                + _total('travel_hours', day_entries)
            )
            worked_hours = task_hours + max(bank_from - bank_to, Decimal(0))
            special_leave_reason_id = next(
                (entry.get('special_leave_reason') for entry in day_entries if entry.get('special_leave_reason')), None
            )

            day = cls(day=day_date)
            day.submitted = True
            day.resource = submission.resource
            day.contract = contract
            day.holiday = bool(day_data.get('hol'))
            day.nwd = bool(day_data.get('nwd'))
            day.data_due_hours = due_hours
            day.data_bank = bank or None
            day.data_bank_to = bank_to or None
            day.data_bank_from = bank_from or None
            day.data_day_shift = _total('day_shift_hours', day_entries) or None
            day.data_night_shift = _total('night_shift_hours', day_entries) or None
            day.data_on_call = _total('on_call_hours', day_entries) or None
            day.data_travel = _total('travel_hours', day_entries) or None
            day.data_holiday = _total('holiday_hours', day_entries) or None
            day.data_leave = _total('leave_hours', day_entries) or None
            day.data_special_leave_hours = _total('special_leave_hours', day_entries) or None
            day.data_special_leave_reason = special_leave_reasons.get(special_leave_reason_id)
            day.data_protocol_number = next(
                (entry.get('protocol_number') for entry in day_entries if entry.get('protocol_number')), None
            )
            day.data_rest = _total('rest_hours', day_entries) or None
            day.data_sick = _total('sick_hours', day_entries) or None
            day.data_overtime = _decimal_value(day_data.get('overtime')) or None
            day.data_meal_voucher = _decimal_value(day_data.get('meal_voucher')) or None
            regular_hours = min(worked_hours, due_hours)
            day.data_regular_hours = regular_hours or None
            day.has_data = bool(day_entries)
            yield day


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
