import datetime
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import translation
from django.utils.translation import gettext as _

from testutils.date_utils import _dt
from testutils.factories import (
    ContractFactory,
    DayEntryFactory,
    ProjectFactory,
    ResourceFactory,
    SpecialLeaveReasonFactory,
    TaskEntryFactory,
    TaskFactory,
    TimesheetSubmissionFactory,
    UserFactory,
)
from testutils.permissions import add_permissions

from krm3.core.models import TimesheetSubmission
from krm3.reports.task import TaskReport
from krm3.utils import i18n

PERIOD = (_dt('2025-06-01'), _dt('2025-07-01'))


def _days(period=PERIOD):
    current = period[0]
    days = []
    while current < period[1]:
        days.append(current)
        current += datetime.timedelta(days=1)
    return days


def _day_headers(period=PERIOD):
    return [f'{i18n.short_day_of_week(day)}\n{day.day}' for day in _days(period)]


def _sheet(report, resource):
    for resource_data, sheet in report.processed_data.resource_sheets:
        if resource_data.resource.pk == resource.pk:
            return resource_data, sheet
    raise AssertionError(f'resource {resource} not found in report')


def _row(sheet, label):
    for row in sheet:
        if str(row[0]) == str(label):
            return row
    raise AssertionError(f'row {label!r} not found in report')


def _cell(row, day):
    return str(row[3 + _days().index(day)])


@pytest.fixture
def task_report_data(db):
    contract_1 = ContractFactory(period=(_dt('2020-01-01'), None))
    contract_2 = ContractFactory(period=(_dt('2020-01-01'), None))
    r1, r2 = contract_1.resource, contract_2.resource
    r1.first_name, r1.last_name = 'Alice', 'Anderson'
    r2.first_name, r2.last_name = 'Bob', 'Brown'
    r1.save(), r2.save()

    project_1 = ProjectFactory(name='Task report project 1')
    project_2 = ProjectFactory(name='Task report project 2')
    project_3 = ProjectFactory(name='Task report project 3')

    task_1 = TaskFactory(project=project_1, period=(_dt('2025-06-15'), _dt('2025-07-31')), resource=r1)
    task_2 = TaskFactory(project=project_2, period=(_dt('2025-06-05'), _dt('2025-06-11')), resource=r1)
    task_3 = TaskFactory(project=project_3, period=(_dt('2025-06-05'), _dt('2025-07-11')), resource=r2)

    day_16 = DayEntryFactory(day=_dt('2025-06-16'), resource=r1, contract=contract_1)
    day_17 = DayEntryFactory(day=_dt('2025-06-17'), resource=r1, contract=contract_1)
    day_22 = DayEntryFactory(day=_dt('2025-06-22'), resource=r1, contract=contract_1)
    day_23 = DayEntryFactory(day=_dt('2025-06-23'), resource=r1, contract=contract_1)
    day_25 = DayEntryFactory(day=_dt('2025-06-25'), resource=r1, contract=contract_1)

    TaskEntryFactory(day_entry=day_16, day_shift_hours=6, night_shift_hours=2, task=task_1)
    TaskEntryFactory(day_entry=day_17, day_shift_hours=7, night_shift_hours=2, task=task_1)
    TaskEntryFactory(day_entry=day_25, day_shift_hours=0, travel_hours=5, task=task_1)
    TaskEntryFactory(day_entry=day_22, day_shift_hours=0, on_call_hours=5, task=task_1)
    TaskEntryFactory(day_entry=day_22, day_shift_hours=0, on_call_hours=3, task=task_2)
    TaskEntryFactory(day_entry=day_23, day_shift_hours=0, on_call_hours=4, task=task_2)
    TaskEntryFactory(day_entry=day_17, day_shift_hours=5, night_shift_hours=3, task=task_2)

    DayEntryFactory(day=_dt('2025-06-18'), asked_holiday=True, resource=r1, contract=contract_1)
    DayEntryFactory(day=_dt('2025-06-19'), is_sick=True, resource=r1, contract=contract_1)
    DayEntryFactory(day=_dt('2025-06-20'), leave_hours=3, resource=r1, contract=contract_1)

    return {'resources': (r1, r2), 'tasks': (task_1, task_2, task_3)}


@pytest.mark.django_db
def test_report_has_one_sheet_per_resource_with_its_headers(admin_user, task_report_data):
    r1, r2 = task_report_data['resources']

    report = TaskReport(PERIOD, admin_user)

    assert [data.resource for data, _sheet in report.processed_data.resource_sheets] == [r1, r2]
    resource_data, sheet = _sheet(report, r1)
    assert str(sheet.headers[0]) == f'{r1.last_name} {r1.first_name}'
    assert sheet.headers[1] == f'{_("Days")} 20'
    assert sheet.headers[2] == f'{_("Total HH")} 160'
    assert list(sheet.headers[3:]) == _day_headers()
    assert resource_data.workdays == 20
    assert str(resource_data.scheduled_hours) in ('160', '160.00')


@pytest.mark.django_db
def test_report_uses_default_schedule_and_calendar_holidays(admin_user, task_report_data):
    contract = ContractFactory(period=(_dt('2020-01-01'), None))
    _report = TaskReport(PERIOD, admin_user)

    resource_data, sheet = _sheet(_report, contract.resource)
    assert resource_data.days[0].date == _dt('2025-06-01')
    assert resource_data.days[0].is_workday is False  # Sunday
    assert resource_data.days[1].is_workday is False  # Italian public holiday
    assert resource_data.days[2].is_workday is True
    assert resource_data.days[2].scheduled_hours == Decimal(8)


@pytest.mark.django_db
def test_report_keeps_fractional_schedules_exact(admin_user):
    schedule = {'mon': 7.6, 'tue': 7.6, 'wed': 7.6, 'thu': 7.6, 'fri': 7.6, 'sat': 0, 'sun': 0}
    contract = ContractFactory(period=(_dt('2020-01-01'), None), working_schedule=schedule)
    task = TaskFactory(resource=contract.resource, period=PERIOD)
    day_entry = DayEntryFactory(day=_dt('2025-06-16'), resource=contract.resource, contract=contract)
    TaskEntryFactory(day_entry=day_entry, day_shift_hours=Decimal('7.6'), task=task)
    DayEntryFactory(day=_dt('2025-06-17'), resource=contract.resource, contract=contract, is_sick=True)

    resource_data, sheet = _sheet(TaskReport(PERIOD, admin_user), contract.resource)

    assert resource_data.workdays == 20
    assert resource_data.scheduled_hours == Decimal(152)
    assert sheet.headers[2] == f'{_("Total HH")} 152'
    assert str(_row(sheet, task)[1]) == '1'
    assert str(_row(sheet, _('Absences'))[1]) == '1'


@pytest.mark.django_db
def test_report_rounds_total_days_to_two_decimals(admin_user):
    schedule = {'mon': 6, 'tue': 6, 'wed': 6, 'thu': 6, 'fri': 6, 'sat': 0, 'sun': 0}
    contract = ContractFactory(period=(_dt('2020-01-01'), None), working_schedule=schedule)
    short_task = TaskFactory(resource=contract.resource, period=PERIOD, title='Short')
    long_task = TaskFactory(resource=contract.resource, period=PERIOD, title='Long')
    day_entry = DayEntryFactory(day=_dt('2025-06-16'), resource=contract.resource, contract=contract)
    TaskEntryFactory(day_entry=day_entry, day_shift_hours=Decimal('0.5'), task=short_task)
    TaskEntryFactory(day_entry=day_entry, day_shift_hours=Decimal(1), task=long_task)

    _resource_data, sheet = _sheet(TaskReport(PERIOD, admin_user), contract.resource)

    assert str(_row(sheet, short_task)[1]) == '0.08'  # 0.5/6
    assert str(_row(sheet, long_task)[1]) == '0.17'  # 1/6, rounded half up
    assert str(_row(sheet, _('Total per day'))[1]) == '0.25'  # 1.5/6


@pytest.mark.django_db
def test_report_task_rows_order_and_totals(admin_user, task_report_data):
    task_1, task_2, _task_3 = task_report_data['tasks']
    r1, _r2 = task_report_data['resources']

    report = TaskReport(PERIOD, admin_user)
    _resource_data, sheet = _sheet(report, r1)

    assert [str(row[0]) for row in sheet] == [
        str(task_1),
        str(task_2),
        _('Total per day'),
        _('Night shift'),
        _('On call'),
        _('Travel'),
        _('Absences'),
    ]
    assert str(_row(sheet, task_1)[1]) == '2.75'  # 8/8 + 9/8 + 5/8
    assert str(_row(sheet, task_1)[2]) == '22'
    assert _cell(_row(sheet, task_1), _dt('2025-06-16')) == '8'
    assert _cell(_row(sheet, task_1), _dt('2025-06-17')) == '9'
    assert str(_row(sheet, _('Total per day'))[2]) == '30'
    assert str(_row(sheet, _('Night shift'))[2]) == '7'
    assert str(_row(sheet, _('On call'))[2]) == '4'  # only workdays contribute to the total
    assert str(_row(sheet, _('Travel'))[2]) == '5'


@pytest.mark.django_db
def test_report_absence_row_uses_markers(admin_user, task_report_data):
    r1, _r2 = task_report_data['resources']

    report = TaskReport(PERIOD, admin_user)
    _resource_data, sheet = _sheet(report, r1)
    absence_row = _row(sheet, _('Absences'))

    assert _cell(absence_row, _dt('2025-06-18')) == 'F'
    assert _cell(absence_row, _dt('2025-06-19')) == 'M'
    assert _cell(absence_row, _dt('2025-06-20')) == 'L'
    assert str(absence_row[2]) == '19'


@pytest.mark.django_db
def test_report_tasks_only_skips_absences(admin_user, task_report_data):
    r1, _r2 = task_report_data['resources']

    report = TaskReport(PERIOD, admin_user, tasks_only=True)
    _resource_data, sheet = _sheet(report, r1)

    assert _('Absences') not in [str(row[0]) for row in sheet]


@pytest.mark.parametrize(
    'filter_kwargs',
    [
        pytest.param(lambda task: {'project': task.project_id}, id='project'),
        pytest.param(lambda task: {'task_title': task.title}, id='task-title'),
    ],
)
@pytest.mark.django_db
def test_report_filters_tasks_and_resources(admin_user, task_report_data, filter_kwargs):
    task_1, task_2, _ = task_report_data['tasks']
    r1, _r2 = task_report_data['resources']

    report = TaskReport(PERIOD, admin_user, **filter_kwargs(task_1))

    assert [data.resource for data, _ in report.processed_data.resource_sheets] == [r1]
    sheet = report.processed_data.resource_sheets[0][1]
    assert str(_row(sheet, task_1)[0]) == str(task_1)
    with pytest.raises(AssertionError):
        _row(sheet, task_2)


@pytest.mark.django_db
def test_report_resource_filter_keeps_all_tasks_of_selected_resource(admin_user, task_report_data):
    _r1, r2 = task_report_data['resources']

    report = TaskReport(PERIOD, admin_user, resource=r2.pk)

    assert [data.resource for data, _ in report.processed_data.resource_sheets] == [r2]


@pytest.mark.django_db
def test_report_ignores_filters_without_permission(task_report_data):
    user = UserFactory()
    own = ResourceFactory(user=user)
    ContractFactory(resource=own, period=(_dt('2020-01-01'), None))
    own_task = TaskFactory(title='Own task', resource=own, period=(_dt('2025-06-01'), None))
    r1, _r2 = task_report_data['resources']

    report = TaskReport(PERIOD, user, resource=r1.pk, project=task_report_data['tasks'][0].project_id, task_title='x')

    assert [data.resource for data, _ in report.processed_data.resource_sheets] == [own]
    sheet = report.processed_data.resource_sheets[0][1]
    assert str(_row(sheet, own_task)[0]) == str(own_task)


@pytest.mark.django_db
def test_report_view_permissions_allow_filtering(task_report_data):
    user = UserFactory()
    add_permissions(user, 'core.view_any_timesheet')
    r1, _r2 = task_report_data['resources']

    report = TaskReport(PERIOD, user, resource=r1.pk)

    assert [data.resource for data, _ in report.processed_data.resource_sheets] == [r1]


@pytest.mark.django_db
def test_submitted_days_use_snapshot_calendar_and_absences(admin_user, task_report_data):
    r1, _r2 = task_report_data['resources']
    task_1 = task_report_data['tasks'][0]
    contract = r1.contract_set.get()
    day = _dt('2025-06-16')
    submission = TimesheetSubmissionFactory.build(
        resource=r1,
        period=PERIOD,
        closed=True,
        timesheet={
            'days': [day.isoformat()],
            'schedule': {day.isoformat(): 8},
            'day_entries': [
                {
                    'id': 100,
                    'day': day.isoformat(),
                    'contract': contract.pk,
                    'due_hours': '8.00',
                    'is_holiday': True,
                    'asked_holiday': True,
                }
            ],
            'task_entries': [],
        },
    )
    TimesheetSubmission.objects.bulk_create([submission])

    report = TaskReport(PERIOD, admin_user)
    resource_data, sheet = _sheet(report, r1)
    assert resource_data.days[15].is_workday is False  # snapshot marks the day as a holiday
    assert resource_data.workdays == 19
    assert _cell(_row(sheet, _('Absences')), day) == 'F'

    # task hours come from the live task entries, not from the snapshot
    assert _cell(_row(sheet, task_1), day) == '8'


@pytest.mark.django_db
def test_report_orders_tasks_by_project_then_title(admin_user, task_report_data):
    r1, _r2 = task_report_data['resources']
    project_a = ProjectFactory(name='Aaa project')
    project_z = ProjectFactory(name='Zzz project')
    TaskFactory(title='Zulu', project=project_a, resource=r1, period=(_dt('2025-06-01'), None))
    TaskFactory(title='Alpha', project=project_z, resource=r1, period=(_dt('2025-06-01'), None))

    report = TaskReport(PERIOD, admin_user)
    _resource_data, sheet = _sheet(report, r1)
    labels = [str(row[0]) for row in sheet]
    assert {f'{project_a}: Zulu', f'{project_z}: Alpha'} <= set(labels)
    assert labels.index(f'{project_a}: Zulu') < labels.index(f'{project_z}: Alpha')


@pytest.mark.django_db
def test_resource_without_tasks_has_no_task_rows(admin_user, task_report_data):
    idle = ResourceFactory(first_name='Idle', last_name='Resource')
    ContractFactory(resource=idle, period=(_dt('2020-01-01'), None))

    report = TaskReport(PERIOD, admin_user)
    resource_data, sheet = _sheet(report, idle)

    assert resource_data.has_tasks is False
    assert [str(row[0]) for row in sheet] == [
        _('Total per day'),
        _('Night shift'),
        _('On call'),
        _('Travel'),
        _('Absences'),
    ]


@pytest.mark.django_db
def test_report_headers_are_translated(admin_user, task_report_data):
    r1, _r2 = task_report_data['resources']

    with translation.override('it'):
        report = TaskReport(PERIOD, admin_user)
        _resource_data, sheet = _sheet(report, r1)

    assert sheet.headers[1] == 'Giorni 20'
    assert sheet.headers[2] == 'Tot HH 160'


@pytest.mark.django_db
def test_report_shows_zero_totals(admin_user, task_report_data):
    idle = ResourceFactory(first_name='Idle', last_name='Resource')
    ContractFactory(resource=idle, period=(_dt('2020-01-01'), None))

    report = TaskReport(PERIOD, admin_user)
    _resource_data, sheet = _sheet(report, idle)

    for label in (_('Total per day'), _('Night shift'), _('On call'), _('Travel'), _('Absences')):
        row = _row(sheet, label)
        assert (str(row[1]), str(row[2])) == ('0', '0'), label
        # daily cells stay blank
        assert _cell(row, _dt('2025-06-16')) == ''


def _count_report_queries(user):
    with CaptureQueriesContext(connection) as ctx:
        TaskReport(PERIOD, user).processed_data  # noqa: B018
    return len(ctx.captured_queries)


@pytest.mark.django_db
def test_report_query_count_does_not_grow_with_special_leaves(admin_user):
    contract = ContractFactory(period=(_dt('2020-01-01'), None))
    reason = SpecialLeaveReasonFactory(title='Blood donation')

    def add_special_leave(day):
        DayEntryFactory(
            day=day,
            resource=contract.resource,
            contract=contract,
            special_leave_hours=8,
            special_leave_reason=reason,
        )

    add_special_leave(_dt('2025-06-16'))
    _count_report_queries(admin_user)  # warm up one-off lookups (config, calendars)
    baseline = _count_report_queries(admin_user)
    for day in (_dt('2025-06-17'), _dt('2025-06-18'), _dt('2025-06-19')):
        add_special_leave(day)

    assert _count_report_queries(admin_user) == baseline


@pytest.mark.django_db
def test_report_query_count_does_not_grow_with_resources(admin_user):
    def add_resource():
        contract = ContractFactory(period=(_dt('2020-01-01'), None))
        task = TaskFactory(resource=contract.resource, period=(_dt('2025-06-01'), None))
        TaskEntryFactory(resource=contract.resource, day=_dt('2025-06-16'), task=task, day_shift_hours=8)

    add_resource()
    _count_report_queries(admin_user)  # warm up one-off lookups (config, calendars)
    baseline = _count_report_queries(admin_user)
    for _i in range(3):
        add_resource()

    assert _count_report_queries(admin_user) == baseline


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


@pytest.mark.django_db
def test_report_query_count_does_not_grow_with_closed_submissions(admin_user):
    def add_resource_with_submission():
        contract = ContractFactory(period=(_dt('2020-01-01'), None))
        entry = {'id': 1000 + contract.pk, 'day': '2025-06-02', 'contract': contract.pk, 'due_hours': '8.00'}
        TimesheetSubmission.objects.bulk_create([_closed_submission(contract.resource, PERIOD, [entry])])

    add_resource_with_submission()
    _count_report_queries(admin_user)  # warm up one-off lookups (config, calendars)
    baseline = _count_report_queries(admin_user)
    for _i in range(3):
        add_resource_with_submission()

    assert _count_report_queries(admin_user) == baseline


@pytest.mark.django_db
def test_report_reads_submissions_referencing_contracts_outside_the_month(admin_user):
    may_contract = ContractFactory(period=(_dt('2025-01-01'), _dt('2025-06-01')))
    resource = may_contract.resource
    june_contract = ContractFactory(resource=resource, period=(_dt('2025-06-01'), None))
    submission = _closed_submission(
        resource,
        (_dt('2025-05-15'), _dt('2025-06-16')),
        [
            {'id': 1, 'day': '2025-05-20', 'contract': may_contract.pk, 'due_hours': '8.00'},
            {
                'id': 2,
                'day': '2025-06-03',
                'contract': june_contract.pk,
                'due_hours': '8.00',
                'asked_holiday': True,
            },
        ],
    )
    TimesheetSubmission.objects.bulk_create([submission])

    report = TaskReport(PERIOD, admin_user)
    _resource_data, sheet = _sheet(report, resource)

    assert _cell(_row(sheet, _('Absences')), _dt('2025-06-03')) == 'F'


@pytest.mark.django_db
def test_report_query_count_does_not_grow_with_submissions_referencing_contracts_outside_the_month(admin_user):
    def add_resource_with_cross_month_submission():
        may_contract = ContractFactory(period=(_dt('2025-01-01'), _dt('2025-06-01')))
        june_contract = ContractFactory(resource=may_contract.resource, period=(_dt('2025-06-01'), None))
        entries = [
            {'id': 1000 + may_contract.pk, 'day': '2025-05-20', 'contract': may_contract.pk, 'due_hours': '8.00'},
            {'id': 1000 + june_contract.pk, 'day': '2025-06-03', 'contract': june_contract.pk, 'due_hours': '8.00'},
        ]
        submission = _closed_submission(may_contract.resource, (_dt('2025-05-15'), _dt('2025-06-16')), entries)
        TimesheetSubmission.objects.bulk_create([submission])

    add_resource_with_cross_month_submission()
    _count_report_queries(admin_user)  # warm up one-off lookups (config, calendars)
    baseline = _count_report_queries(admin_user)
    for _i in range(3):
        add_resource_with_cross_month_submission()

    assert _count_report_queries(admin_user) == baseline


@pytest.mark.django_db
def test_report_query_count_does_not_grow_with_special_leave_in_closed_submissions(admin_user):
    def add_resource_with_special_leave():
        contract = ContractFactory(period=(_dt('2020-01-01'), None))
        entry = {
            'id': 1000 + contract.pk,
            'day': '2025-06-02',
            'contract': contract.pk,
            'due_hours': '8.00',
            'special_leave_hours': '8.00',
            'special_leave_reason': SpecialLeaveReasonFactory().pk,
        }
        TimesheetSubmission.objects.bulk_create([_closed_submission(contract.resource, PERIOD, [entry])])

    add_resource_with_special_leave()
    _count_report_queries(admin_user)  # warm up one-off lookups (config, calendars)
    baseline = _count_report_queries(admin_user)
    for _i in range(3):
        add_resource_with_special_leave()

    assert _count_report_queries(admin_user) == baseline


def _report_day(report, resource, day):
    resource_data, _sheet_data = _sheet(report, resource)
    return next(report_day for report_day in resource_data.days if report_day.date == day)


@pytest.mark.parametrize(
    ('day', 'entry_fields', 'expected'),
    [
        pytest.param(
            _dt('2025-06-03'), {'asked_holiday': True}, {'holiday_hours': Decimal(8)}, id='holiday-takes-schedule'
        ),
        pytest.param(_dt('2025-06-03'), {'is_sick': True}, {'sick_hours': Decimal(8)}, id='sick-takes-schedule'),
        pytest.param(
            _dt('2025-06-03'),
            {'asked_holiday': True, 'due_hours': Decimal(6)},
            {'holiday_hours': Decimal(6)},
            id='entry-due-hours-win',
        ),
        pytest.param(
            _dt('2025-06-07'), {'asked_holiday': True}, {'holiday_hours': Decimal(0)}, id='nothing-due-on-saturday'
        ),
        pytest.param(
            _dt('2025-06-02'), {'is_sick': True}, {'sick_hours': Decimal(0)}, id='nothing-due-on-public-holiday'
        ),
        pytest.param(
            _dt('2025-06-03'),
            {'leave_hours': Decimal(2), 'special_leave_hours': Decimal(3)},
            {'leave_hours': Decimal(2), 'special_leave_hours': Decimal(3)},
            id='leaves-as-entered',
        ),
    ],
)
@pytest.mark.django_db
def test_live_day_absences_count_the_due_hours(admin_user, day, entry_fields, expected):
    contract = ContractFactory(period=(_dt('2020-01-01'), None))
    DayEntryFactory(resource=contract.resource, contract=contract, day=day, **entry_fields)

    report_day = _report_day(TaskReport(PERIOD, admin_user), contract.resource, day)

    absences = ('holiday_hours', 'sick_hours', 'leave_hours', 'special_leave_hours')
    assert {name: getattr(report_day, name) for name in absences} == dict.fromkeys(absences, Decimal(0)) | expected


@pytest.mark.django_db
def test_live_day_on_call_hours_count_every_task(admin_user):
    contract = ContractFactory(period=(_dt('2020-01-01'), None))
    resource = contract.resource
    shown = TaskFactory(project=ProjectFactory(), period=contract.period, resource=resource)
    hidden = TaskFactory(project=ProjectFactory(), period=contract.period, resource=resource)
    day = _dt('2025-06-03')
    entry = DayEntryFactory(resource=resource, contract=contract, day=day)
    TaskEntryFactory(day_entry=entry, task=shown, day_shift_hours=1, on_call_hours=2, travel_hours=1)
    TaskEntryFactory(day_entry=entry, task=hidden, day_shift_hours=1, on_call_hours=3, travel_hours=4)

    report_day = _report_day(TaskReport(PERIOD, admin_user, project=shown.project_id), resource, day)

    # on-call hours of every task of the day; night and travel hours of the tasks shown only
    assert report_day.on_call_hours == Decimal(5)
    assert report_day.travel_hours == Decimal(1)
    assert report_day.task_hours == {shown.pk: Decimal(2)}


@pytest.mark.django_db
def test_submitted_day_absences_and_on_call_hours_come_from_the_snapshot(admin_user):
    contract = ContractFactory(period=(_dt('2020-01-01'), None))
    resource = contract.resource
    task = TaskFactory(project=ProjectFactory(), period=contract.period, resource=resource)
    day = _dt('2025-06-03')
    live_entry = DayEntryFactory(resource=resource, contract=contract, day=day)
    TaskEntryFactory(day_entry=live_entry, task=task, day_shift_hours=0, on_call_hours=1)
    submission = _closed_submission(
        resource,
        PERIOD,
        [{'id': 100, 'day': day.isoformat(), 'contract': contract.pk, 'due_hours': '6.00', 'is_sick': True}],
    )
    submission.timesheet['task_entries'] = [{'id': 200, 'day_entry': 100, 'task': task.pk, 'on_call_hours': '4.00'}]
    TimesheetSubmission.objects.bulk_create([submission])

    report_day = _report_day(TaskReport(PERIOD, admin_user), resource, day)

    # the snapshot entry's due hours, not the live schedule's 8
    assert (report_day.is_workday, report_day.sick_hours) == (True, Decimal(6))
    assert report_day.on_call_hours == Decimal(4)
