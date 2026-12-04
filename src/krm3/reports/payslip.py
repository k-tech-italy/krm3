from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from typing import TYPE_CHECKING, Any, Self, cast, override

import tablib
from constance import config
from django.db.models import Prefetch
from django.utils.translation import gettext_lazy as _
from ktcalendars import KTDateRange, KTDay

from krm3.core.models import Contract, DayEntry, Resource, SpecialLeaveReason, TimesheetSubmission, User
from krm3.reports.generator import Period, ReportGenerator
from krm3.timesheet.report.queries import resources_in_period
from krm3.timesheet.utils import calculate_regular_hours
from krm3.utils import i18n

if TYPE_CHECKING:
    from krm3.core.models import TaskEntry

    class PreparedResource(Resource):
        contract_set: Any
        dayentry_set: Any
        timesheetsubmission_set: Any


REPORT_FIELDS: tuple[tuple[str, object], ...] = (
    ('bank', _('Bank hours')),
    ('due_hours', _('Due hours')),
    ('regular_hours', _('Regular hours')),
    ('day_hours', _('Day shift hours')),
    ('night_hours', _('Night shift hours')),
    ('on_call_hours', _('On call')),
    ('travel_hours', _('Travel')),
    ('holiday_hours', _('Holiday')),
    ('leave_hours', _('Leave')),
    ('rest_hours', _('Rest')),
    ('overtime_hours', _('Overtime')),
    ('meal_vouchers', _('Meal voucher')),
)

EXPORT_FIELDS: tuple[tuple[str, object], ...] = (
    ('regular_hours', _('Regular hours')),
    ('night_shift', _('Night shift')),
    ('on_call', _('On call')),
    ('holiday', _('Holiday')),
    ('leave', _('Leave')),
    ('sick', _('Sick')),
    ('rest', _('Rest')),
    ('overtime', _('Overtime')),
    ('meal_voucher', _('Meal voucher')),
)

EXPORT_FIELD_MAP: dict[str, str] = {
    'night_shift': 'night_hours',
    'on_call': 'on_call_hours',
    'holiday': 'holiday_hours',
    'leave': 'leave_hours',
    'rest': 'rest_hours',
    'overtime': 'overtime_hours',
    'meal_voucher': 'meal_vouchers',
}


def _decimal(value: object) -> Decimal:
    return Decimal(str(value or 0))


def _schedule_value(schedule: Mapping[Any, Any], raw_day: str, day: dt.date) -> Decimal:
    return _decimal(schedule.get(raw_day, schedule.get(day)))


def _contract_due_hours(contract: Contract, contract_day: KTDay | None) -> Decimal:
    if contract_day is None or contract_day.is_holiday:
        return Decimal(0)
    return Decimal(contract.work_schedule[contract_day.day_of_week_short.casefold()])


@dataclass(frozen=True)
class _ContractCalendarDay:
    contract_day: KTDay | None

    @classmethod
    def get(cls, contract: Contract, day: dt.date, cache: _CalendarDayCache) -> Self:
        key = (contract.pk, day)
        if key not in cache:
            cache[key] = cls(contract_day=contract.get_ktday(day, silent=True))
        return cache[key]

    @property
    def holiday(self) -> bool:
        return bool(self.contract_day and self.contract_day.is_holiday)


type _CalendarDayCache = dict[tuple[int, dt.date], _ContractCalendarDay]


def _snapshot_holiday(contracts: Sequence[Contract], day: dt.date, cache: _CalendarDayCache) -> bool:
    contract = next((contract for contract in contracts if day in contract.period), None)
    if contract is None:
        return False
    return _ContractCalendarDay.get(contract, day, cache).holiday


def _snapshot_reasons(submissions: Iterable[TimesheetSubmission]) -> dict[int, str]:
    reason_ids: set[int] = set()
    for submission in submissions:
        timesheet = submission.timesheet or {}
        entries = timesheet.get('day_entries', timesheet.get('time_entries', []))
        for entry in entries:
            if entry.get('special_leave_reason') is not None:
                reason_ids.add(int(entry['special_leave_reason']))
    return {reason.pk: reason.title for reason in SpecialLeaveReason.objects.filter(pk__in=reason_ids)}


def _current_snapshot_days(
    timesheet: Mapping[str, Any],
    reasons: Mapping[int, str],
    contracts: Sequence[Contract],
    calendar_cache: _CalendarDayCache,
) -> dict[dt.date, PayslipDayData]:
    schedule = timesheet.get('schedule', {})
    result: dict[dt.date, PayslipDayData] = {}
    for raw_day in timesheet.get('days', []):
        day = dt.date.fromisoformat(str(raw_day))
        due_hours = _schedule_value(schedule, str(raw_day), day)
        holiday = _snapshot_holiday(contracts, day, calendar_cache)
        result[day] = PayslipDayData(
            due_hours=due_hours,
            is_workday=not holiday and due_hours > 0,
            holiday=holiday,
            submitted=True,
        )

    for entry in timesheet.get('day_entries', []):
        raw_day = str(entry['day'])
        day = dt.date.fromisoformat(raw_day)
        bank = _decimal(entry.get('bank'))
        due_hours = _decimal(entry.get('due_hours'))
        day_hours = _decimal(entry.get('day_hours'))
        night_hours = _decimal(entry.get('night_hours'))
        travel_hours = _decimal(entry.get('travel_hours'))
        reason_id = entry.get('special_leave_reason')
        holiday = bool(entry.get('is_holiday'))
        result[day] = PayslipDayData(
            bank=bank,
            due_hours=due_hours,
            regular_hours=calculate_regular_hours(
                worked_hours=day_hours + night_hours + travel_hours,
                bank=bank,
                due_hours=due_hours,
            ),
            day_hours=day_hours,
            night_hours=night_hours,
            on_call_hours=_decimal(entry.get('on_call_hours')),
            travel_hours=travel_hours,
            holiday_hours=due_hours if entry.get('asked_holiday') else Decimal(0),
            leave_hours=_decimal(entry.get('leave_hours')),
            rest_hours=_decimal(entry.get('rest_hours')),
            overtime_hours=_decimal(entry.get('overtime_hours')),
            meal_vouchers=int(entry.get('meal_voucher') or 0),
            is_workday=not holiday and due_hours > 0,
            holiday=holiday,
            submitted=True,
            special_leave_hours=_decimal(entry.get('special_leave_hours')),
            special_leave_reason=reasons.get(int(reason_id)) if reason_id is not None else None,
            protocol_number=entry.get('protocol_number'),
            is_sick=bool(entry.get('is_sick')),
            sick_hours=due_hours if entry.get('is_sick') else Decimal(0),
        )
    return result


def _legacy_snapshot_days(timesheet: Mapping[str, Any], reasons: Mapping[int, str]) -> dict[dt.date, PayslipDayData]:
    schedule = timesheet.get('schedule', {})
    entries_by_date: dict[str, list[Mapping[str, Any]]] = {}
    for entry in timesheet.get('time_entries', []):
        entries_by_date.setdefault(str(entry['date']), []).append(entry)

    result: dict[dt.date, PayslipDayData] = {}
    for raw_day, day_data in timesheet.get('days', {}).items():
        day_key = str(raw_day)
        day = dt.date.fromisoformat(day_key)
        entries = entries_by_date.get(day_key, [])
        bank_to = sum((_decimal(entry.get('bank_to')) for entry in entries), Decimal(0))
        bank_from = sum((_decimal(entry.get('bank_from')) for entry in entries), Decimal(0))
        due_hours = _schedule_value(schedule, day_key, day)
        day_hours = sum((_decimal(entry.get('day_shift_hours')) for entry in entries), Decimal(0))
        night_hours = sum((_decimal(entry.get('night_shift_hours')) for entry in entries), Decimal(0))
        travel_hours = sum((_decimal(entry.get('travel_hours')) for entry in entries), Decimal(0))
        worked_hours = day_hours + night_hours + travel_hours + max(bank_from - bank_to, Decimal(0))
        reason_id = next(
            (entry.get('special_leave_reason') for entry in entries if entry.get('special_leave_reason')),
            None,
        )
        protocol_number = next(
            (entry.get('protocol_number') for entry in entries if entry.get('protocol_number')),
            None,
        )
        parsed_sick_hours = [_decimal(entry.get('sick_hours')) for entry in entries]
        holiday = bool(day_data.get('hol'))
        result[day] = PayslipDayData(
            bank=bank_to - bank_from,
            due_hours=due_hours,
            regular_hours=min(worked_hours, due_hours),
            day_hours=day_hours,
            night_hours=night_hours,
            on_call_hours=sum((_decimal(entry.get('on_call_hours')) for entry in entries), Decimal(0)),
            travel_hours=travel_hours,
            holiday_hours=sum((_decimal(entry.get('holiday_hours')) for entry in entries), Decimal(0)),
            leave_hours=sum((_decimal(entry.get('leave_hours')) for entry in entries), Decimal(0)),
            rest_hours=sum((_decimal(entry.get('rest_hours')) for entry in entries), Decimal(0)),
            overtime_hours=_decimal(day_data.get('overtime')),
            meal_vouchers=int(day_data.get('meal_voucher') or 0),
            is_workday=not bool(day_data.get('nwd')) and due_hours > 0,
            holiday=holiday,
            submitted=True,
            special_leave_hours=sum((_decimal(entry.get('special_leave_hours')) for entry in entries), Decimal(0)),
            special_leave_reason=reasons.get(int(reason_id)) if reason_id is not None else None,
            protocol_number=protocol_number,
            is_sick=any(value > 0 for value in parsed_sick_hours),
            sick_hours=sum(parsed_sick_hours, Decimal(0)),
        )
    return result


def _snapshot_days(
    timesheet: Mapping[str, Any],
    reasons: Mapping[int, str],
    contracts: Sequence[Contract],
    calendar_cache: _CalendarDayCache,
) -> dict[dt.date, PayslipDayData]:
    if 'day_entries' in timesheet:
        return _current_snapshot_days(timesheet, reasons, contracts, calendar_cache)
    return _legacy_snapshot_days(timesheet, reasons)


def _export_value(day: PayslipDayData, key: str) -> Decimal | int | None:
    if key.startswith('special_leave_'):
        reason = key.removeprefix('special_leave_')
        return day.special_leave_hours if day.special_leave_reason == reason else None
    if key.startswith('sick_'):
        protocol = key.removeprefix('sick_')
        return day.effective_sick_hours if day.is_sick and day.protocol_number == protocol else None
    if key == 'sick':
        return day.effective_sick_hours if day.is_sick and not day.protocol_number else None
    value = getattr(day, EXPORT_FIELD_MAP.get(key, key))
    return value or None


def _export_labels(days: tuple[PayslipDayData, ...]) -> list[PayslipRowLabel]:
    entries: list[tuple[str, object, bool]] = []
    reasons = sorted({day.special_leave_reason for day in days if day.special_leave_reason and day.special_leave_hours})
    protocols = sorted(
        {day.protocol_number for day in days if day.is_sick and day.protocol_number and day.effective_sick_hours > 0}
    )
    for key, label in EXPORT_FIELDS:
        visible = key != 'sick' or any(
            day.is_sick and not day.protocol_number and day.effective_sick_hours > 0 for day in days
        )
        entries.append((key, label, visible))
        if key == 'leave':
            entries.extend(
                (f'special_leave_{reason}', _('Special leave ({sl_title})').format(sl_title=reason), True)
                for reason in reasons
            )
        if key == 'sick':
            entries.extend(
                (f'sick_{protocol}', _('Sick {protocol}').format(protocol=protocol), True) for protocol in protocols
            )
    return [PayslipRowLabel(index, key, label, visible) for index, (key, label, visible) in enumerate(entries)]


@dataclass(frozen=True)
class PayslipDayData:
    bank: Decimal = Decimal(0)
    due_hours: Decimal = Decimal(0)
    regular_hours: Decimal = Decimal(0)
    day_hours: Decimal = Decimal(0)
    night_hours: Decimal = Decimal(0)
    on_call_hours: Decimal = Decimal(0)
    travel_hours: Decimal = Decimal(0)
    holiday_hours: Decimal = Decimal(0)
    leave_hours: Decimal = Decimal(0)
    rest_hours: Decimal = Decimal(0)
    overtime_hours: Decimal = Decimal(0)
    meal_vouchers: int = 0
    is_workday: bool = False
    submitted: bool = False
    holiday: bool = False
    special_leave_hours: Decimal = Decimal(0)
    special_leave_reason: str | None = None
    protocol_number: str | None = None
    is_sick: bool = False
    sick_hours: Decimal | None = None

    @property
    def effective_sick_hours(self) -> Decimal:
        return self.sick_hours if self.sick_hours is not None else self.due_hours

    @classmethod
    def from_entry(
        cls,
        entry: DayEntry | None,
        task_entries: Iterable[TaskEntry] = (),
        contract: Contract | None = None,
        *,
        calendar_day: _ContractCalendarDay | None = None,
    ) -> Self:
        if entry is None:
            return cls()

        tasks = tuple(task_entries)
        bank = Decimal(entry.bank)
        contract = contract if contract is not None else entry.contract
        if calendar_day is None and contract is not None:
            calendar_day = _ContractCalendarDay(contract_day=contract.get_ktday(entry.day, silent=True))
        contract_day = calendar_day.contract_day if calendar_day is not None else None
        contract_due_hours = _contract_due_hours(contract, contract_day) if contract is not None else Decimal(0)
        due_hours = Decimal(entry.due_hours)
        if not due_hours and not entry.is_holiday:
            due_hours = contract_due_hours

        def hours(task_attr: str, entry_value: Any) -> Decimal:
            if tasks:
                return sum((Decimal(getattr(task, task_attr)) for task in tasks), Decimal(0))
            return Decimal(entry_value)

        day_hours = hours('day_shift_hours', entry.day_hours)
        night_hours = hours('night_shift_hours', entry.night_hours)
        on_call_hours = hours('on_call_hours', entry.on_call_hours)
        travel_hours = hours('travel_hours', entry.travel_hours)

        return cls(
            bank=bank,
            due_hours=due_hours,
            regular_hours=calculate_regular_hours(
                worked_hours=day_hours + night_hours + travel_hours,
                bank=bank,
                due_hours=due_hours,
            ),
            day_hours=day_hours,
            night_hours=night_hours,
            on_call_hours=on_call_hours,
            travel_hours=travel_hours,
            holiday_hours=due_hours if entry.asked_holiday else Decimal(0),
            leave_hours=Decimal(entry.leave_hours),
            rest_hours=Decimal(entry.rest_hours),
            overtime_hours=Decimal(entry.overtime_hours),
            meal_vouchers=entry.meal_voucher,
            is_workday=not entry.is_holiday and contract_due_hours > 0,
            submitted=entry.closed,
            holiday=entry.is_holiday,
            special_leave_hours=Decimal(entry.special_leave_hours),
            special_leave_reason=entry.special_leave_reason.title if entry.special_leave_reason else None,
            protocol_number=entry.protocol_number,
            is_sick=entry.is_sick,
            sick_hours=due_hours if entry.is_sick else Decimal(0),
        )

    @classmethod
    def from_contract(
        cls, contract: Contract | None, day: dt.date, *, calendar_day: _ContractCalendarDay | None = None
    ) -> Self:
        if contract is None:
            return cls()
        if calendar_day is None:
            calendar_day = _ContractCalendarDay(contract_day=contract.get_ktday(day, silent=True))
        if calendar_day.contract_day is None:
            raise ValueError(_('Date outside contract period'))
        due_hours = _contract_due_hours(contract, calendar_day.contract_day)
        return cls(due_hours=due_hours, is_workday=due_hours > 0, holiday=calendar_day.holiday)


@dataclass(frozen=True)
class PayslipRowLabel:
    order: int
    key: str
    label: object
    visible: bool = True


@dataclass(frozen=True)
class PayslipRow:
    label: PayslipRowLabel
    values: tuple[Decimal | int | None, ...]

    def export(self) -> tuple[object, ...]:
        values = tuple(None if value == 0 else value for value in self.values)
        if not any(value is not None for value in values):
            return (self.label.label, '', *values)
        total = sum((Decimal(value or 0) for value in values if value is not None), Decimal(0))
        return (self.label.label, total, *values)


@dataclass(frozen=True)
class PayslipDay:
    date: dt.date
    live: PayslipDayData
    persisted: bool
    snapshot: PayslipDayData | None = None

    @property
    def export(self) -> PayslipDayData:
        return self.snapshot if self.snapshot is not None else self.live

    @property
    def day_of_week_short_i18n(self) -> str:
        return i18n.short_day_of_week(self.date)


@dataclass(frozen=True)
class PayslipResourceData:
    index: int
    resource: Resource
    days: tuple[PayslipDay, ...]

    @property
    def label(self) -> str:
        return f'{self.index} - {self.resource.last_name} {self.resource.first_name}'

    @property
    def export_label(self) -> str:
        return f'{self.index} - {self.resource.last_name.upper()} {self.resource.first_name}'

    @property
    def has_data(self) -> bool:
        return any(day.persisted or day.snapshot is not None for day in self.days)

    @property
    def workdays(self) -> int:
        return sum(day.live.is_workday for day in self.days)

    @cached_property
    def export_days(self) -> tuple[PayslipDayData, ...]:
        return tuple(day.export for day in self.days)

    @property
    def export_rows(self) -> list[PayslipRow]:
        days = self.export_days
        return [
            PayslipRow(label=label, values=tuple(_export_value(day, label.key) for day in days))
            for label in _export_labels(days)
            if label.visible
        ]


type PayslipRawData = list[PayslipResourceData]


class PayslipDatabook(tablib.Databook):
    def __init__(self, raw_data: PayslipRawData, dates: tuple[dt.date, ...]) -> None:
        super().__init__()
        self._raw_data = raw_data
        self._dates = dates

    @property
    def resource_sheets(self) -> list[tuple[PayslipResourceData, tablib.Dataset]]:
        return list(zip(self._raw_data, self.sheets(), strict=True))

    @cached_property
    def export_days(self) -> list[tuple[PayslipDayData, ...]]:
        return [resource.export_days for resource in self._raw_data]

    @cached_property
    def export_sheets(self) -> list[tablib.Dataset]:
        headers = [_('Days'), _('Total HH'), *[f'{i18n.short_day_of_week(day)}\n{day.day}' for day in self._dates]]
        sheets = []
        for resource_data, days in zip(self._raw_data, self.export_days, strict=True):
            working_days = sum(day.is_workday for day in days)
            sheet_headers = [_('Days {working_days}').format(working_days=working_days), *headers[1:]]
            sheet = tablib.Dataset(title=resource_data.label, headers=sheet_headers)
            sheet.append((resource_data.export_label, '', *['X' if day.holiday else '' for day in days]))
            for row in resource_data.export_rows:
                sheet.append(row.export())
            sheets.append(sheet)
        return sheets

    @cached_property
    def export_data(self) -> list[tuple[PayslipResourceData, tablib.Dataset, tuple[PayslipDayData, ...]]]:
        return list(zip(self._raw_data, self.export_sheets, self.export_days, strict=True))


class PayslipReport(ReportGenerator[PayslipRawData, PayslipDatabook, [User, Iterable[str]]]):
    @override
    def __init__(
        self,
        period: Period,
        user: User,
        contract_types: Iterable[str] = (Contract.ContractType.EMPLOYEE,),
    ) -> None:
        # explicit signature: the generic's parameter list carries neither names nor defaults, so type
        # checkers would otherwise treat `contract_types` as a required positional-only argument
        super().__init__(period, user, contract_types)

    @cached_property
    def default_schedule(self) -> dict[str, Any]:
        """Parse the configured default schedule once, and only if a contract needs it."""
        return json.loads(config.DEFAULT_RESOURCE_SCHEDULE)

    @override
    def _collect(
        self,
        user: User,
        contract_types: Iterable[str] = (Contract.ContractType.EMPLOYEE,),
    ) -> PayslipRawData:
        last_day = self.period_end - dt.timedelta(days=1)
        period = KTDateRange.from_start_end(self.period_start, last_day)
        resources = resources_in_period(
            start_date=self.period_start,
            end_date=last_day,
            tasks=False,
            project_id=None,
        ).order_by('last_name', 'first_name')
        contracts = (
            Contract.objects.filter(period__overlap=period).order_by('period').select_related('base_in__country')
        )

        if user.has_any_perm('core.manage_any_timesheet', 'core.view_any_timesheet'):
            resources = resources.filter(
                contract__period__overlap=period,
                contract__contract_type__in=contract_types,
            ).distinct()
        else:
            resources = resources.filter(user=user)

        submissions = TimesheetSubmission.objects.get_closed_in_period(self.period_start, last_day, resources)
        resources = resources.prefetch_related(
            Prefetch('contract_set', queryset=contracts),
            'dayentry_set__special_leave_reason',
            'dayentry_set__taskentry_set',
            Prefetch('timesheetsubmission_set', queryset=submissions.order_by('period')),
        )

        result: PayslipRawData = []
        calendar_cache: _CalendarDayCache = {}
        for index, resource in enumerate(resources, start=1):
            resource = cast('PreparedResource', resource)
            entries = {entry.day: entry for entry in resource.dayentry_set.all()}
            task_entries = {entry.day: list(entry.taskentry_set.all()) for entry in entries.values()}
            resource_contracts = list(resource.contract_set.all())
            resource_submissions = list(resource.timesheetsubmission_set.all())
            reasons = _snapshot_reasons(resource_submissions)
            snapshots: dict[dt.date, PayslipDayData] = {}
            for submission in resource_submissions:
                snapshots.update(
                    _snapshot_days(submission.timesheet or {}, reasons, resource_contracts, calendar_cache)
                )

            days = []
            for day in self.dates():
                entry = entries.get(day)
                contract = next((contract for contract in resource_contracts if day in contract.period), None)
                if contract is not None:
                    contract.working_schedule = contract.working_schedule or self.default_schedule
                calendar_day = _ContractCalendarDay.get(contract, day, calendar_cache) if contract else None
                if entry is not None:
                    values = PayslipDayData.from_entry(
                        entry, task_entries.get(day, ()), contract=contract, calendar_day=calendar_day
                    )
                else:
                    values = PayslipDayData.from_contract(contract, day, calendar_day=calendar_day)
                days.append(PayslipDay(date=day, live=values, persisted=entry is not None, snapshot=snapshots.get(day)))
            result.append(PayslipResourceData(index=index, resource=resource, days=tuple(days)))
        return result

    @override
    def _process(self, raw_data: PayslipRawData) -> PayslipDatabook:
        dates = tuple(self.dates())
        headers = [
            _('Days'),
            _('Total HH'),
            *[f'{i18n.short_day_of_week(day)}\n{day.day}' for day in dates],
        ]
        databook = PayslipDatabook(raw_data, dates)
        for resource_data in raw_data:
            sheet = tablib.Dataset(title=resource_data.label, headers=headers)
            self._append_html_rows(sheet, resource_data.days)
            databook.add_sheet(sheet)
        return databook

    @classmethod
    def _append_html_rows(cls, sheet: tablib.Dataset, days: tuple[PayslipDay, ...]) -> None:
        for field_name, label in REPORT_FIELDS:
            values = tuple(getattr(day.live, field_name) for day in days)
            cls._append_html_row(sheet, label, values)
            if field_name == 'leave_hours':
                cls._append_special_leave_rows(sheet, days)
                cls._append_sick_rows(sheet, days)

    @classmethod
    def _append_special_leave_rows(cls, sheet: tablib.Dataset, days: tuple[PayslipDay, ...]) -> None:
        reasons = sorted(
            {
                day.live.special_leave_reason
                for day in days
                if day.live.special_leave_reason and day.live.special_leave_hours
            }
        )
        for reason in reasons:
            values = tuple(
                day.live.special_leave_hours if day.live.special_leave_reason == reason else Decimal(0) for day in days
            )
            cls._append_html_row(sheet, _('Special leave ({title})').format(title=reason), values)

    @classmethod
    def _append_sick_rows(cls, sheet: tablib.Dataset, days: tuple[PayslipDay, ...]) -> None:
        protocols = sorted({day.live.protocol_number or '' for day in days if day.live.is_sick}) or ['']
        for protocol in protocols:
            values = tuple(
                day.live.effective_sick_hours
                if day.live.is_sick and (day.live.protocol_number or '') == protocol
                else Decimal(0)
                for day in days
            )
            label = _('Sick {protocol}').format(protocol=protocol) if protocol else _('Sick')
            cls._append_html_row(sheet, label, values)

    @staticmethod
    def _append_html_row(sheet: tablib.Dataset, label: object, values: Sequence[Decimal | int]) -> None:
        total = sum((Decimal(value) for value in values), Decimal(0))
        sheet.append((label, total, *values))
