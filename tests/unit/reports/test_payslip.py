import datetime as dt
from decimal import Decimal

import pytest
from django.utils.translation import gettext as _

from testutils.date_utils import _dt
from testutils.factories import ContractFactory, DayEntryFactory, ResourceFactory, UserFactory

from krm3.core.models import Contract
from krm3.reports.payslip import PayslipReport, PayslipDayData
from krm3.utils import i18n

PERIOD = (_dt('2025-06-02'), _dt('2025-06-04'))
CONTRACT_PERIOD = (_dt('2025-06-01'), _dt('2025-07-01'))


def _days(period=PERIOD) -> list[dt.date]:
    days = []
    day = period[0]
    while day < period[1]:
        days.append(day)
        day += dt.timedelta(days=1)
    return days


def _day_headers(period=PERIOD) -> list[str]:
    return [f'{i18n.short_day_of_week(day)}\n{day.day}' for day in _days(period)]


def _row(sheet, label: str) -> dict:
    return next(row for row in sheet.dict if row[_('Days')] == label)


def test_payslip_values_from_contract_without_contract_is_empty():
    assert PayslipDayData.from_contract(None, _dt('2025-06-03')) == PayslipDayData()


@pytest.mark.django_db
def test_payslip_values_from_contract_uses_schedule():
    contract = ContractFactory(
        period=CONTRACT_PERIOD,
        working_schedule={'mon': 8, 'tue': 4, 'wed': 0, 'thu': 8, 'fri': 8, 'sat': 0, 'sun': 0},
    )

    values = PayslipDayData.from_contract(contract, _dt('2025-06-03'))

    assert values.due_hours == Decimal('4.00')
    assert values.is_workday is True
    assert values.bank == Decimal(0)
    assert values.submitted is False


@pytest.mark.django_db
def test_payslip_values_from_contract_zero_due_hours_is_not_workday():
    contract = ContractFactory(
        period=CONTRACT_PERIOD,
        working_schedule={'mon': 8, 'tue': 4, 'wed': 0, 'thu': 8, 'fri': 8, 'sat': 0, 'sun': 0},
    )

    values = PayslipDayData.from_contract(contract, _dt('2025-06-04'))

    assert values.due_hours == Decimal(0)
    assert values.is_workday is False


@pytest.mark.django_db
def test_payslip_report_builds_live_sheet_for_resource():
    user = UserFactory(is_superuser=True)
    resource = ResourceFactory()
    contract = ContractFactory(resource=resource, period=CONTRACT_PERIOD)
    DayEntryFactory(
        resource=resource,
        contract=contract,
        day=_days()[0],
        due_hours=Decimal('7.50'),
        day_hours=Decimal('6.00'),
        night_hours=Decimal('1.50'),
    )

    report = PayslipReport(PERIOD, user, [Contract.ContractType.EMPLOYEE])

    sheet = report.processed_data.sheets()[0]
    assert sheet.title == f'1 - {resource.last_name} {resource.first_name}'
    assert list(sheet.headers) == [_('Days'), _('Total HH'), *_day_headers()]
    row = _row(sheet, _('Regular hours'))
    assert row[_('Total HH')] == Decimal('7.50')
    assert row[_day_headers()[0]] == Decimal('7.50')
    assert row[_day_headers()[1]] == Decimal(0)


@pytest.mark.django_db
def test_payslip_report_limits_resources_for_regular_user():
    user = UserFactory()
    own = ResourceFactory(user=user)
    other = ResourceFactory()
    for resource in (own, other):
        ContractFactory(resource=resource, period=CONTRACT_PERIOD)

    report = PayslipReport(PERIOD, user, [Contract.ContractType.EMPLOYEE])

    assert [sheet.title for sheet in report.processed_data.sheets()] == [f'1 - {own.last_name} {own.first_name}']


@pytest.mark.django_db
def test_payslip_report_filters_contract_types():
    user = UserFactory(is_superuser=True)
    employee = ResourceFactory()
    contractor = ResourceFactory()
    ContractFactory(resource=employee, period=CONTRACT_PERIOD, contract_type=Contract.ContractType.EMPLOYEE)
    ContractFactory(resource=contractor, period=CONTRACT_PERIOD, contract_type=Contract.ContractType.CONTRACTOR)

    report = PayslipReport(PERIOD, user, [Contract.ContractType.EMPLOYEE])

    assert [sheet.title for sheet in report.processed_data.sheets()] == [
        f'1 - {employee.last_name} {employee.first_name}'
    ]


@pytest.mark.django_db
def test_payslip_report_orders_resources_by_last_name():
    user = UserFactory(is_superuser=True)
    zulu = ResourceFactory(first_name='Ada', last_name='Zulu')
    alpha = ResourceFactory(first_name='Grace', last_name='Alpha')
    for resource in (zulu, alpha):
        ContractFactory(resource=resource, period=CONTRACT_PERIOD)

    report = PayslipReport(PERIOD, user, [Contract.ContractType.EMPLOYEE])

    assert [sheet.title for sheet in report.processed_data.sheets()] == [
        '1 - Alpha Grace',
        '2 - Zulu Ada',
    ]


@pytest.mark.django_db
def test_payslip_report_fills_missing_days_from_contract_schedule():
    user = UserFactory(is_superuser=True)
    resource = ResourceFactory()
    period = (_dt('2025-06-03'), _dt('2025-06-06'))
    ContractFactory(
        resource=resource,
        period=CONTRACT_PERIOD,
        working_schedule={'mon': 8, 'tue': 4, 'wed': 0, 'thu': 8, 'fri': 8, 'sat': 0, 'sun': 0},
    )

    report = PayslipReport(period, user, [Contract.ContractType.EMPLOYEE])

    row = _row(report.processed_data.sheets()[0], _('Due hours'))
    assert [row[header] for header in _day_headers(period)] == [Decimal('4.00'), Decimal(0), Decimal('8.00')]
    assert row[_('Total HH')] == Decimal('12.00')
