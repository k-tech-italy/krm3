import datetime as dt
from decimal import Decimal

import pytest
from django.conf import settings
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils.translation import gettext as _

from testutils.date_utils import _dt
from testutils.factories import (
    ContractFactory,
    DayEntryFactory,
    ExtraHolidayFactory,
    ResourceFactory,
    SpecialLeaveReasonFactory,
    TaskEntryFactory,
    TaskFactory,
    TimesheetSubmissionFactory,
    UserFactory,
    create_contract_without_scheduled_hours,
)

from krm3.core.models import Contract, TimesheetSubmission
from krm3.reports.payslip import PayslipDayData, PayslipReport
from krm3.utils import i18n
from krm3.utils._extra_holidays import extra_holidays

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


def _export_row(sheet, label: str) -> tuple:
    return next(tuple(row.values()) for row in sheet.dict if str(next(iter(row.values()))) == str(label))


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
def test_payslip_values_from_contract_keeps_fractional_schedule_exact():
    contract = ContractFactory(
        period=CONTRACT_PERIOD,
        working_schedule={'mon': 7.6, 'tue': 7.6, 'wed': 7.6, 'thu': 7.6, 'fri': 7.6, 'sat': 0, 'sun': 0},
    )

    values = PayslipDayData.from_contract(contract, _dt('2025-06-03'))

    assert values.due_hours == Decimal('7.6')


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
def test_payslip_values_from_contract_outside_period_raises():
    contract = ContractFactory(period=CONTRACT_PERIOD)

    with pytest.raises(ValueError, match='Date outside contract period'):
        PayslipDayData.from_contract(contract, _dt('2025-08-01'))


@pytest.mark.django_db
def test_payslip_values_from_entry_uses_contract_schedule_for_due_hours_and_workday():
    contract = ContractFactory(
        period=CONTRACT_PERIOD,
        working_schedule={'mon': 8, 'tue': 4, 'wed': 0, 'thu': 8, 'fri': 8, 'sat': 0, 'sun': 0},
    )
    entry = DayEntryFactory(contract=contract, day=_dt('2025-06-03'), due_hours=Decimal(0))

    values = PayslipDayData.from_entry(entry)

    assert values.due_hours == Decimal('4.00')
    assert values.is_workday is True


@pytest.mark.django_db
def test_payslip_values_from_entry_holiday_does_not_use_contract_schedule():
    contract = ContractFactory(
        period=CONTRACT_PERIOD,
        working_schedule={'mon': 8, 'tue': 4, 'wed': 0, 'thu': 8, 'fri': 8, 'sat': 0, 'sun': 0},
    )
    entry = DayEntryFactory(contract=contract, day=_dt('2025-06-03'), due_hours=Decimal(0), is_holiday=True)

    values = PayslipDayData.from_entry(entry)

    assert values.due_hours == Decimal(0)
    assert values.is_workday is False


@pytest.mark.django_db
def test_payslip_values_from_entry_sums_task_hours():
    contract = ContractFactory(period=CONTRACT_PERIOD)
    entry = DayEntryFactory(
        resource=contract.resource, contract=contract, day=_dt('2025-06-03'), due_hours=Decimal('8.00')
    )
    task = TaskFactory(resource=contract.resource, contract=contract, period=contract.period)
    TaskEntryFactory(
        day_entry=entry,
        task=task,
        day_shift_hours=Decimal('5.00'),
        night_shift_hours=Decimal('2.00'),
    )

    values = PayslipDayData.from_entry(entry, entry.taskentry_set.all())

    assert values.day_hours == Decimal('5.00')
    assert values.night_hours == Decimal('2.00')
    assert values.regular_hours == Decimal('7.00')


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
def test_payslip_report_reuses_prefetched_contracts():
    user = UserFactory(is_superuser=True)
    resource = ResourceFactory()
    contract = ContractFactory(resource=resource, period=CONTRACT_PERIOD)
    for day in _days():
        DayEntryFactory(resource=resource, contract=contract, day=day, due_hours=Decimal(8), day_hours=Decimal(8))

    with CaptureQueriesContext(connection) as queries:
        PayslipReport(PERIOD, user, [Contract.ContractType.EMPLOYEE])

    statements = [query['sql'] for query in queries.captured_queries]
    assert not [sql for sql in statements if 'FROM "core_contract"' in sql and '"core_contract"."id" =' in sql]
    assert not [sql for sql in statements if 'FROM "core_city"' in sql]
    assert not [sql for sql in statements if 'FROM "core_country"' in sql]
    constance_value_queries = sum(
        'SELECT "constance_constance"."id", "constance_constance"."value" FROM' in sql for sql in statements
    )
    assert constance_value_queries <= 1


@pytest.mark.parametrize(
    ('custom_schedule', 'expected_constance_queries'),
    (
        pytest.param(False, 1, id='default-schedule-read-once'),
        pytest.param(True, 0, id='custom-schedule-skips-config'),
    ),
)
@pytest.mark.django_db
def test_payslip_report_reads_default_schedule_lazily(custom_schedule, expected_constance_queries):
    user = UserFactory(is_superuser=True)
    for _index in range(3):
        resource = ResourceFactory()
        contract = (
            create_contract_without_scheduled_hours(resource, CONTRACT_PERIOD)
            if custom_schedule
            else ContractFactory(resource=resource, period=CONTRACT_PERIOD)
        )
        DayEntryFactory(
            resource=resource, contract=contract, day=_days()[0], due_hours=Decimal(8), day_hours=Decimal(8)
        )

    with CaptureQueriesContext(connection) as queries:
        report = PayslipReport(PERIOD, user, [Contract.ContractType.EMPLOYEE])

    statements = [query['sql'] for query in queries.captured_queries]
    constance_queries = sum(
        'SELECT "constance_constance"."id", "constance_constance"."value" FROM' in sql for sql in statements
    )
    assert constance_queries == expected_constance_queries

    if not custom_schedule:
        due_hours = _row(report.processed_data.sheets()[0], _('Due hours'))
        # No day entry on the second day: its due hours come from the resolved default schedule.
        assert due_hours[_day_headers()[1]] == Decimal(8)


@pytest.mark.django_db
def test_payslip_report_reuses_contract_calendar_days(monkeypatch):
    user = UserFactory(is_superuser=True)
    resource = ResourceFactory()
    contract = create_contract_without_scheduled_hours(resource, CONTRACT_PERIOD)
    for day in _days():
        DayEntryFactory(resource=resource, contract=contract, day=day, due_hours=Decimal(8))
    submission = TimesheetSubmissionFactory(resource=resource, period=PERIOD)
    TimesheetSubmission.objects.filter(pk=submission.pk).update(timesheet=submission.calculate_timesheet())

    calls = []
    original_get_ktday = Contract.get_ktday

    def spy_get_ktday(self, day, silent=False):
        calls.append((self.pk, day.date if hasattr(day, 'date') else day))
        return original_get_ktday(self, day, silent=silent)

    monkeypatch.setattr(Contract, 'get_ktday', spy_get_ktday)

    PayslipReport(PERIOD, user, [Contract.ContractType.EMPLOYEE])

    assert len(calls) == len(_days())
    assert set(calls) == {(contract.pk, day) for day in _days()}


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


@pytest.mark.django_db
def test_payslip_report_export_falls_back_to_live_data_without_submission():
    user = UserFactory(is_superuser=True)
    resource = ResourceFactory()
    contract = create_contract_without_scheduled_hours(resource, PERIOD)
    DayEntryFactory(
        resource=resource,
        contract=contract,
        day=_days()[0],
        due_hours=Decimal('8.00'),
        day_hours=Decimal('6.00'),
        night_hours=Decimal('1.50'),
    )

    report = PayslipReport(PERIOD, user, [Contract.ContractType.EMPLOYEE])

    row = _export_row(report.processed_data.export_sheets[0], _('Regular hours'))
    assert row[2] == Decimal('7.50')


@pytest.mark.django_db
def test_payslip_report_export_prefers_submission_snapshot():
    user = UserFactory(is_superuser=True)
    resource = ResourceFactory()
    contract = create_contract_without_scheduled_hours(resource, PERIOD)
    DayEntryFactory(
        resource=resource,
        contract=contract,
        day=_days()[0],
        due_hours=Decimal('8.00'),
        day_hours=Decimal('6.00'),
        night_hours=Decimal('1.50'),
    )
    submission = TimesheetSubmissionFactory(resource=resource, period=PERIOD)
    snapshot = submission.calculate_timesheet()
    snapshot['day_entries'][0].update({'due_hours': '8.00', 'day_hours': '8.00', 'night_hours': '0.00'})
    TimesheetSubmission.objects.filter(pk=submission.pk).update(timesheet=snapshot)

    report = PayslipReport(PERIOD, user, [Contract.ContractType.EMPLOYEE])

    live_row = _row(report.processed_data.sheets()[0], _('Regular hours'))
    export_row = _export_row(report.processed_data.export_sheets[0], _('Regular hours'))
    assert live_row[_day_headers()[0]] == Decimal('7.50')
    assert export_row[1] == Decimal('8.00')
    assert export_row[2] == Decimal('8.00')


@pytest.mark.django_db
def test_payslip_report_export_parses_legacy_submission():
    user = UserFactory(is_superuser=True)
    resource = ResourceFactory()
    create_contract_without_scheduled_hours(resource, PERIOD)
    submission = TimesheetSubmissionFactory(resource=resource, period=PERIOD)
    day = str(_days()[0])
    TimesheetSubmission.objects.filter(pk=submission.pk).update(
        timesheet={
            'days': {day: {'hol': False, 'nwd': False, 'meal_voucher': 1}},
            'time_entries': [{'date': day, 'day_shift_hours': '7.00'}],
            'schedule': {day: 8},
        }
    )

    report = PayslipReport(PERIOD, user, [Contract.ContractType.EMPLOYEE])

    assert _export_row(report.processed_data.export_sheets[0], _('Regular hours'))[2] == Decimal('7.00')
    assert _export_row(report.processed_data.export_sheets[0], _('Meal voucher'))[2] == 1


@pytest.mark.django_db
def test_payslip_report_export_uses_legacy_sick_hours():
    user = UserFactory(is_superuser=True)
    resource = ResourceFactory()
    create_contract_without_scheduled_hours(resource, PERIOD)
    submission = TimesheetSubmissionFactory(resource=resource, period=PERIOD)
    day = str(_days()[0])
    TimesheetSubmission.objects.filter(pk=submission.pk).update(
        timesheet={
            'days': {day: {'hol': False, 'nwd': False}},
            'time_entries': [{'date': day, 'sick_hours': '4.00', 'protocol_number': 'P123'}],
            'schedule': {day: 8},
        }
    )

    report = PayslipReport(PERIOD, user, [Contract.ContractType.EMPLOYEE])

    label = _('Sick {protocol}').format(protocol='P123')
    assert _export_row(report.processed_data.export_sheets[0], label)[2] == Decimal('4.00')


@pytest.mark.django_db
def test_payslip_report_export_marks_holiday_from_current_submission():
    user = UserFactory(is_superuser=True)
    resource = ResourceFactory()
    period = (_dt('2030-03-04'), _dt('2030-03-07'))
    day = period[0]
    create_contract_without_scheduled_hours(resource, period)
    extra_holidays.clear()
    ExtraHolidayFactory(period=(day, day + dt.timedelta(days=1)), country_codes=[settings.HOLIDAYS_CALENDAR])
    submission = TimesheetSubmissionFactory(resource=resource, period=period)
    TimesheetSubmission.objects.filter(pk=submission.pk).update(timesheet=submission.calculate_timesheet())

    report = PayslipReport(period, user, [Contract.ContractType.EMPLOYEE])

    markers = tuple(report.processed_data.export_sheets[0].dict[0].values())[2:]
    assert markers == ('X', '', '')


@pytest.mark.django_db
def test_payslip_report_export_adds_special_leave_and_sick_rows():
    user = UserFactory(is_superuser=True)
    resource = ResourceFactory()
    contract = create_contract_without_scheduled_hours(resource, PERIOD)
    reason = SpecialLeaveReasonFactory(title='Vacation')
    DayEntryFactory(
        resource=resource,
        contract=contract,
        day=_days()[0],
        due_hours=Decimal('8.00'),
        day_hours=Decimal('6.00'),
        special_leave_hours=Decimal('2.00'),
        special_leave_reason=reason,
    )
    DayEntryFactory(
        resource=resource,
        contract=contract,
        day=_days()[1],
        due_hours=Decimal('8.00'),
        is_sick=True,
        protocol_number='P123',
    )

    report = PayslipReport(PERIOD, user, [Contract.ContractType.EMPLOYEE])

    labels = [str(row[0]) for row in (tuple(row.values()) for row in report.processed_data.export_sheets[0].dict)]
    assert _('Special leave ({sl_title})').format(sl_title='Vacation') in labels
    assert _('Sick {protocol}').format(protocol='P123') in labels
    assert str(_('Sick')) not in labels


@pytest.mark.django_db
def test_payslip_report_export_omits_sick_rows_without_sick_hours():
    """Zero-hour sick flags can be saved through the API/admin, although the UI blocks them.

    Such entries must not produce empty Sick rows in the XLSX export. The HTML databook
    still shows them, so the fix is deliberately limited to the export path.
    """
    period = (_dt('2025-06-02'), _dt('2025-06-05'))
    days = _days(period)
    user = UserFactory(is_superuser=True)
    resource = ResourceFactory()
    contract = create_contract_without_scheduled_hours(resource, period)
    DayEntryFactory(resource=resource, contract=contract, day=days[0], due_hours=Decimal('8.00'))
    DayEntryFactory(resource=resource, contract=contract, day=days[1], is_sick=True)
    DayEntryFactory(
        resource=resource,
        contract=contract,
        day=days[2],
        is_sick=True,
        protocol_number='456',
    )

    report = PayslipReport(period, user, [Contract.ContractType.EMPLOYEE])

    labels = [str(row[0]) for row in (tuple(row.values()) for row in report.processed_data.export_sheets[0].dict)]
    assert _('Regular hours') in labels
    assert str(_('Sick')) not in labels
    assert _('Sick {protocol}').format(protocol='456') not in labels

    html_labels = [str(row[0]) for row in report.processed_data.sheets()[0]]
    assert str(_('Sick')) in html_labels
    assert _('Sick {protocol}').format(protocol='456') in html_labels


def _closed_submission(resource, period, day_entries):
    days = sorted(entry['day'] for entry in day_entries)
    return TimesheetSubmissionFactory.build(
        resource=resource,
        period=period,
        closed=True,
        timesheet={
            'days': days,
            'schedule': dict.fromkeys(days, 8),
            'day_entries': day_entries,
            'task_entries': [],
        },
    )


def _count_report_queries(user):
    with CaptureQueriesContext(connection) as ctx:
        PayslipReport(PERIOD, user, Contract.ContractType.values).processed_data  # noqa: B018
    return len(ctx.captured_queries)


@pytest.mark.django_db
def test_payslip_report_query_count_does_not_grow_with_special_leave_in_closed_submissions():
    user = UserFactory(is_superuser=True)

    def add_resource_with_special_leave():
        contract = ContractFactory(period=CONTRACT_PERIOD)
        entry = {
            'id': 1000 + contract.pk,
            'day': str(PERIOD[0]),
            'contract': contract.pk,
            'due_hours': '8.00',
            'special_leave_hours': '8.00',
            'special_leave_reason': SpecialLeaveReasonFactory().pk,
        }
        TimesheetSubmission.objects.bulk_create([_closed_submission(contract.resource, CONTRACT_PERIOD, [entry])])

    add_resource_with_special_leave()
    _count_report_queries(user)  # warm up one-off lookups (config, calendars)
    baseline = _count_report_queries(user)
    for _i in range(3):
        add_resource_with_special_leave()

    assert _count_report_queries(user) == baseline


@pytest.mark.django_db
def test_payslip_report_reads_submissions_referencing_contracts_outside_the_month():
    user = UserFactory(is_superuser=True)
    may_contract = ContractFactory(period=(_dt('2025-01-01'), CONTRACT_PERIOD[0]))
    resource = may_contract.resource
    june_contract = ContractFactory(resource=resource, period=(CONTRACT_PERIOD[0], None))
    reason = SpecialLeaveReasonFactory(title='Blood donation')
    submission = _closed_submission(
        resource,
        (_dt('2025-05-15'), _dt('2025-06-16')),
        [
            {'id': 1, 'day': '2025-05-20', 'contract': may_contract.pk, 'due_hours': '8.00'},
            {
                'id': 2,
                'day': str(PERIOD[0]),
                'contract': june_contract.pk,
                'due_hours': '8.00',
                'special_leave_hours': '8.00',
                'special_leave_reason': reason.pk,
            },
        ],
    )
    TimesheetSubmission.objects.bulk_create([submission])

    report = PayslipReport(PERIOD, user, Contract.ContractType.values)

    label = _('Special leave ({title})').format(title='Blood donation')
    assert _export_row(report.processed_data.export_sheets[0], label)[2] == Decimal('8.00')


@pytest.mark.django_db
def test_payslip_report_reads_each_contract_day_calendar_once_with_snapshots(monkeypatch):
    user = UserFactory(is_superuser=True)
    contract = ContractFactory(period=CONTRACT_PERIOD)
    days = [day.isoformat() for day in _days()]
    # snapshot days without an entry take their holiday from the contract calendar, as the live days do
    submission = TimesheetSubmissionFactory.build(
        resource=contract.resource,
        period=PERIOD,
        closed=True,
        timesheet={'days': days, 'schedule': dict.fromkeys(days, 8), 'day_entries': [], 'task_entries': []},
    )
    TimesheetSubmission.objects.bulk_create([submission])

    calls = []
    original_get_ktday = Contract.get_ktday

    def spy_get_ktday(self, day, silent=False):
        calls.append((self.pk, day.date if hasattr(day, 'date') else day))
        return original_get_ktday(self, day, silent=silent)

    monkeypatch.setattr(Contract, 'get_ktday', spy_get_ktday)

    PayslipReport(PERIOD, user, [Contract.ContractType.EMPLOYEE])

    assert sorted(calls) == [(contract.pk, day) for day in _days()]
