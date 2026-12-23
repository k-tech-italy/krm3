"""Decode the timesheet snapshots that closed submissions keep, for the reports.

`TimesheetSubmission.calculate_timesheet()` writes the snapshot through `TimesheetDTO` and `TimesheetSerializer`.
Two formats exist:

* the current one stores the day and task entries as serialized: they are decoded back into unsaved `DayEntry`
  and `TaskEntry` objects, the same inputs the reports read for live days (`SnapshotDay`);
* the legacy one, saved before `DayEntry` and `TaskEntry` existed, stores `time_entries` whose holiday, sick and
  other figures are already final, e.g. partial holidays: they are kept as stored (`LegacySnapshotDay`).

Decoding runs no queries: the caller passes the contracts and special leave reasons the snapshots refer to.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from krm3.core.models import DayEntry, TaskEntry
from krm3.reports.days import ContractHolidays

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from krm3.core.models import Contract, SpecialLeaveReason, TimesheetSubmission


@dataclass(frozen=True)
class SnapshotDay:
    """A day of a current-format snapshot: the entries as they were when the timesheet was closed."""

    date: dt.date
    contract: Contract | None
    is_holiday: bool
    """The entry's holiday flag, or for days without an entry the contract calendar's."""
    due_hours: Decimal
    """The entry's due hours, or for days without an entry the scheduled hours."""
    day_entry: DayEntry | None = None
    task_entries: tuple[TaskEntry, ...] = ()
    meal_vouchers: int = 0
    """The meal vouchers computed when the timesheet was closed."""


@dataclass(frozen=True)
class LegacySnapshotDay:
    """A day of a legacy snapshot (`time_entries`): the stored figures, already final."""

    date: dt.date
    contract: Contract | None
    """The given contract covering the day: legacy entries carry no contract."""
    is_holiday: bool
    is_workday: bool
    due_hours: Decimal
    has_entries: bool = False
    bank_to: Decimal = Decimal(0)
    bank_from: Decimal = Decimal(0)
    day_shift_hours: Decimal = Decimal(0)
    night_shift_hours: Decimal = Decimal(0)
    on_call_hours: Decimal = Decimal(0)
    travel_hours: Decimal = Decimal(0)
    holiday_hours: Decimal = Decimal(0)
    leave_hours: Decimal = Decimal(0)
    special_leave_hours: Decimal = Decimal(0)
    rest_hours: Decimal = Decimal(0)
    sick_hours: Decimal = Decimal(0)
    special_leave_reason: SpecialLeaveReason | None = None
    protocol_number: str | None = None
    overtime_hours: Decimal = Decimal(0)
    """Stored per day only by later legacy snapshots."""
    meal_vouchers: int = 0
    """Stored per day only by later legacy snapshots."""

    @property
    def bank(self) -> Decimal:
        return self.bank_to - self.bank_from

    @property
    def regular_hours(self) -> Decimal:
        worked_hours = self.day_shift_hours + self.night_shift_hours + self.travel_hours
        return min(worked_hours + max(self.bank_from - self.bank_to, Decimal(0)), self.due_hours)

    @property
    def is_sick(self) -> bool:
        return self.sick_hours > 0


def snapshot_special_leave_reason_ids(submission: TimesheetSubmission) -> set[int]:
    """Return the ids of the special leave reasons referenced by a submission's snapshot, in either format."""
    timesheet = submission.timesheet or {}
    entries = timesheet.get('day_entries', timesheet.get('time_entries', []))
    return {int(entry['special_leave_reason']) for entry in entries if entry.get('special_leave_reason') is not None}


def contracts_span(
    start: dt.date, last_day: dt.date, submissions: Iterable[TimesheetSubmission]
) -> tuple[dt.date, dt.date | None]:
    """Return the first and last day (`None` if open-ended) of the contracts needed to decode `submissions`.

    A report from `start` to `last_day` decodes the snapshots of the submissions overlapping it, which refer to the
    contracts of their whole period: the span covers both, so the report loads them all in one query.
    """
    end: dt.date | None = last_day
    for submission in submissions:
        start = min(start, submission.period.lower)
        if end is not None:
            upper = submission.period.upper
            end = None if upper is None else max(end, upper - dt.timedelta(days=1))
    return start, end


def decode_submission(
    submission: TimesheetSubmission,
    *,
    contracts: Sequence[Contract],
    special_leave_reasons: Mapping[int, SpecialLeaveReason],
    holidays: ContractHolidays | None = None,
) -> list[SnapshotDay] | list[LegacySnapshotDay]:
    """Decode the snapshot of a closed submission, one item per day of the snapshot, without queries.

    :param submission: the closed `TimesheetSubmission`.
    :param contracts: the resource's contracts ordered by period, loaded with `base_in__country` for the calendar.
        They must include every contract the snapshot's day entries refer to: a missing one is corrupt data and
        raises `KeyError`. Days without an entry and not covered by any of them have no contract.
    :param special_leave_reasons: the special leave reasons by id (see `snapshot_special_leave_reason_ids`);
        referenced reasons missing from the mapping, e.g. deleted since, are left empty.
    :param holidays: the holiday lookups to share with the rest of a report, if any.
    :return: `SnapshotDay`s for a current-format snapshot, `LegacySnapshotDay`s for a legacy one.
    """
    timesheet = submission.timesheet or {}
    if 'day_entries' in timesheet:
        return _decode_current(
            submission,
            timesheet,
            contracts,
            special_leave_reasons,
            holidays if holidays is not None else ContractHolidays(),
        )
    return _decode_legacy(timesheet, contracts, special_leave_reasons)


def _decimal(value: object) -> Decimal:
    return Decimal(str(value or 0))


def _covering_contract(contracts: Iterable[Contract], day: dt.date) -> Contract | None:
    return next((contract for contract in contracts if day in contract.period), None)


def _decode_current(
    submission: TimesheetSubmission,
    timesheet: Mapping[str, Any],
    contracts: Sequence[Contract],
    special_leave_reasons: Mapping[int, SpecialLeaveReason],
    holidays: ContractHolidays,
) -> list[SnapshotDay]:
    contracts_by_id = {contract.pk: contract for contract in contracts}
    schedule = timesheet.get('schedule', {})

    day_entries: dict[int, DayEntry] = {}
    meal_vouchers: dict[int, int] = {}
    for data in timesheet.get('day_entries', []):
        reason_id = data.get('special_leave_reason')
        threshold = data.get('meal_voucher_threshold')
        day_entries[data['id']] = DayEntry(
            id=data['id'],
            day=dt.date.fromisoformat(data['day']),
            resource_id=submission.resource_id,
            contract=contracts_by_id[data['contract']],
            comment=data.get('comment'),
            bank=_decimal(data.get('bank')),
            due_hours=_decimal(data.get('due_hours')),
            travel_hours=_decimal(data.get('travel_hours')),
            day_hours=_decimal(data.get('day_hours')),
            night_hours=_decimal(data.get('night_hours')),
            on_call_hours=_decimal(data.get('on_call_hours')),
            is_holiday=bool(data.get('is_holiday')),
            asked_holiday=bool(data.get('asked_holiday')),
            leave_hours=_decimal(data.get('leave_hours')),
            special_leave_hours=_decimal(data.get('special_leave_hours')),
            special_leave_reason=special_leave_reasons.get(int(reason_id)) if reason_id is not None else None,
            protocol_number=data.get('protocol_number'),
            is_sick=bool(data.get('is_sick')),
            rest_hours=_decimal(data.get('rest_hours')),
            overtime_hours=_decimal(data.get('overtime_hours')),
            meal_voucher_threshold=int(threshold) if threshold is not None else None,
        )
        meal_vouchers[data['id']] = int(data.get('meal_voucher') or 0)

    task_entries: dict[int, list[TaskEntry]] = {}
    for data in timesheet.get('task_entries', []):
        day_entry = day_entries.get(data['day_entry'])
        if day_entry is None:
            continue
        task_entries.setdefault(day_entry.pk, []).append(
            TaskEntry(
                id=data['id'],
                day_entry=day_entry,
                task_id=data['task'],
                day_shift_hours=_decimal(data.get('day_shift_hours')),
                night_shift_hours=_decimal(data.get('night_shift_hours')),
                on_call_hours=_decimal(data.get('on_call_hours')),
                travel_hours=_decimal(data.get('travel_hours')),
                comment=data.get('comment'),
                metadata=data.get('metadata'),
            )
        )

    entries_by_date = {entry.day: entry for entry in day_entries.values()}
    result = []
    for raw_day in timesheet.get('days', []):
        day = dt.date.fromisoformat(str(raw_day))
        entry = entries_by_date.get(day)
        if entry is not None:
            result.append(
                SnapshotDay(
                    date=day,
                    contract=entry.contract,
                    is_holiday=entry.is_holiday,
                    due_hours=entry.due_hours,
                    day_entry=entry,
                    task_entries=tuple(task_entries.get(entry.pk, ())),
                    meal_vouchers=meal_vouchers[entry.pk],
                )
            )
            continue
        contract = _covering_contract(contracts, day)
        result.append(
            SnapshotDay(
                date=day,
                contract=contract,
                is_holiday=contract is not None and holidays.is_holiday(contract, day),
                due_hours=_decimal(schedule.get(str(raw_day))),
            )
        )
    return result


def _decode_legacy(
    timesheet: Mapping[str, Any],
    contracts: Sequence[Contract],
    special_leave_reasons: Mapping[int, SpecialLeaveReason],
) -> list[LegacySnapshotDay]:
    schedule = timesheet.get('schedule', {})
    entries_by_date: dict[str, list[Mapping[str, Any]]] = {}
    for entry in timesheet.get('time_entries', []):
        entries_by_date.setdefault(str(entry['date']), []).append(entry)

    def total(entries: list[Mapping[str, Any]], key: str) -> Decimal:
        return sum((_decimal(entry.get(key)) for entry in entries), Decimal(0))

    def first(entries: list[Mapping[str, Any]], key: str) -> Any:
        return next((entry[key] for entry in entries if entry.get(key)), None)

    result = []
    for raw_day, day_data in timesheet.get('days', {}).items():
        day = dt.date.fromisoformat(str(raw_day))
        entries = entries_by_date.get(str(raw_day), [])
        reason_id = first(entries, 'special_leave_reason')
        result.append(
            LegacySnapshotDay(
                date=day,
                contract=_covering_contract(contracts, day),
                is_holiday=bool(day_data.get('hol')),
                is_workday=not day_data.get('nwd'),
                due_hours=_decimal(schedule.get(str(raw_day))),
                has_entries=bool(entries),
                bank_to=total(entries, 'bank_to'),
                bank_from=total(entries, 'bank_from'),
                day_shift_hours=total(entries, 'day_shift_hours'),
                night_shift_hours=total(entries, 'night_shift_hours'),
                on_call_hours=total(entries, 'on_call_hours'),
                travel_hours=total(entries, 'travel_hours'),
                holiday_hours=total(entries, 'holiday_hours'),
                leave_hours=total(entries, 'leave_hours'),
                special_leave_hours=total(entries, 'special_leave_hours'),
                rest_hours=total(entries, 'rest_hours'),
                sick_hours=total(entries, 'sick_hours'),
                special_leave_reason=special_leave_reasons.get(int(reason_id)) if reason_id is not None else None,
                protocol_number=first(entries, 'protocol_number'),
                overtime_hours=_decimal(day_data.get('overtime')),
                meal_vouchers=int(day_data.get('meal_voucher') or 0),
            )
        )
    return result
