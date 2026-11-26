from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Self, cast, override

import tablib
from django.db.models import Prefetch
from django.utils.translation import gettext_lazy as _
from ktcalendars import KTDateRange

from krm3.core.models import Contract, DayEntry, Resource, User
from krm3.reports.generator import ReportGenerator
from krm3.timesheet.report.queries import resources_in_period
from krm3.utils import i18n

if TYPE_CHECKING:

    class PreparedResource(Resource):
        contract_set: Any
        dayentry_set: Any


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

    @classmethod
    def from_entry(cls, entry: DayEntry | None) -> Self:
        if entry is None:
            return cls()
        return cls(
            bank=Decimal(entry.bank),
            due_hours=Decimal(entry.due_hours),
            regular_hours=entry.regular_hours,
            day_hours=Decimal(entry.day_hours),
            night_hours=Decimal(entry.night_hours),
            on_call_hours=Decimal(entry.on_call_hours),
            travel_hours=Decimal(entry.travel_hours),
            holiday_hours=Decimal(entry.due_hours) if entry.asked_holiday else Decimal(0),
            leave_hours=Decimal(entry.leave_hours),
            rest_hours=Decimal(entry.rest_hours),
            overtime_hours=Decimal(entry.overtime_hours),
            meal_vouchers=entry.meal_voucher,
            is_workday=entry.is_workday,
            submitted=entry.closed,
        )

    @classmethod
    def from_contract(cls, contract: Contract | None, day: dt.date) -> Self:
        if contract is None:
            return cls()
        due_hours = contract.get_due_hours(day)
        return cls(due_hours=due_hours, is_workday=due_hours > 0)


@dataclass(frozen=True)
class PayslipDay:
    date: dt.date
    live: PayslipDayData
    persisted: bool


@dataclass(frozen=True)
class PayslipResourceData:
    index: int
    resource: Resource
    days: tuple[PayslipDay, ...]

    @property
    def label(self) -> str:
        return f'{self.index} - {self.resource.last_name} {self.resource.first_name}'


type PayslipRawData = list[PayslipResourceData]


class PayslipDatabook(tablib.Databook):
    """Databook holding the live sheets of a payslip report."""


class PayslipReport(ReportGenerator[PayslipRawData, PayslipDatabook, [User, Iterable[str]]]):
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
        contracts = Contract.objects.filter(period__overlap=period).order_by('period')

        if user.has_any_perm('core.manage_any_timesheet', 'core.view_any_timesheet'):
            resources = resources.filter(
                contract__period__overlap=period,
                contract__contract_type__in=contract_types,
            ).distinct()
        else:
            resources = resources.filter(user=user)

        resources = resources.prefetch_related(
            Prefetch('contract_set', queryset=contracts),
            'dayentry_set__special_leave_reason',
        )

        result: PayslipRawData = []
        for index, resource in enumerate(resources, start=1):
            resource = cast('PreparedResource', resource)
            entries = {entry.day: entry for entry in resource.dayentry_set.all()}
            resource_contracts = list(resource.contract_set.all())
            days = []
            for day in self.dates():
                entry = entries.get(day)
                if entry is not None:
                    values = PayslipDayData.from_entry(entry)
                else:
                    contract = next((contract for contract in resource_contracts if day in contract.period), None)
                    values = PayslipDayData.from_contract(contract, day)
                days.append(PayslipDay(date=day, live=values, persisted=entry is not None))
            result.append(PayslipResourceData(index=index, resource=resource, days=tuple(days)))
        return result

    @override
    def _process(self, raw_data: PayslipRawData) -> PayslipDatabook:
        headers = [
            _('Days'),
            _('Total HH'),
            *[f'{i18n.short_day_of_week(day)}\n{day.day}' for day in self.dates()],
        ]
        databook = PayslipDatabook()
        for resource_data in raw_data:
            sheet = tablib.Dataset(title=resource_data.label, headers=headers)
            for field_name, label in REPORT_FIELDS:
                values = [getattr(day.live, field_name) for day in resource_data.days]
                sheet.append((label, sum(values, Decimal(0)), *values))
            databook.add_sheet(sheet)
        return databook
