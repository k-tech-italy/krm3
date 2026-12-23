from datetime import date, timedelta
from unittest.mock import patch

import pytest
from django.contrib import admin
from django.test import RequestFactory
from django.urls import reverse
from testutils.factories import (
    ContractFactory,
    DayEntryFactory,
    ResourceFactory,
    TaskEntryFactory,
    TimesheetSubmissionFactory,
)

from krm3.core.models import DayEntry, TaskEntry, TimesheetSubmission
from krm3.timesheet.admin import DayEntryAdmin, TaskEntryAdmin


def test_admin_cannot_change_or_delete_entries_in_closed_submission(admin_user):
    day_entry = DayEntryFactory()
    task_entry = TaskEntryFactory(day_entry=day_entry, resource=day_entry.resource)
    day_entry.day_hours = day_entry.contract.get_due_hours(day_entry.day)
    day_entry.save()
    TimesheetSubmissionFactory(
        resource=day_entry.resource,
        period=(day_entry.day, day_entry.day + timedelta(days=1)),
        closed=True,
    )
    day_entry.refresh_from_db()
    task_entry.refresh_from_db()

    request = RequestFactory().get('/')
    request.user = admin_user
    day_entry_admin = DayEntryAdmin(model=day_entry.__class__, admin_site=None)
    task_entry_admin = TaskEntryAdmin(model=task_entry.__class__, admin_site=None)

    assert day_entry_admin.has_change_permission(request, day_entry) is False
    assert day_entry_admin.has_delete_permission(request, day_entry) is False
    assert task_entry_admin.has_change_permission(request, task_entry) is False
    assert task_entry_admin.has_delete_permission(request, task_entry) is False


@pytest.mark.parametrize(
    ('params', 'expected'),
    [
        pytest.param('', {'jan', 'feb'}, id='no-filter'),
        pytest.param('?period__range__gte=2025-02-01', {'feb'}, id='lower-only'),
        pytest.param('?period__range__lte=2025-01-31', {'jan'}, id='upper-only'),
        pytest.param(
            '?period__range__gte=2025-01-15&period__range__lte=2025-02-15', {'jan', 'feb'}, id='overlapping-both'
        ),
        pytest.param('?period__range__gte=random&period__range__lte=string', set(), id='invalid-dates'),
    ],
)
def test_timesheet_submission_changelist_period_filter(admin_client, params, expected):
    submissions = {
        'jan': TimesheetSubmissionFactory(period=(date(2025, 1, 1), date(2025, 2, 1))),
        'feb': TimesheetSubmissionFactory(period=(date(2025, 2, 1), date(2025, 3, 1))),
    }

    response = admin_client.get(reverse('admin:core_timesheetsubmission_changelist') + params)

    assert response.status_code == 200
    shown = {obj.pk for obj in response.context['cl'].result_list}
    assert shown == {submissions[key].pk for key in expected}


def test_timesheet_submission_view_entries_redirects_to_filtered_task_entries(admin_client):
    included_entry = TaskEntryFactory(day=True)
    included_entry.day_entry.day_hours = included_entry.day_entry.contract.get_due_hours(included_entry.day_entry.day)
    included_entry.day_entry.save()
    submission = TimesheetSubmissionFactory(
        period=(included_entry.day_entry.day, included_entry.day_entry.day + timedelta(days=1)),
        resource=included_entry.day_entry.resource,
    )
    excluded_entry = TaskEntryFactory(day=True)
    excluded_entry.day_entry.day_hours = excluded_entry.day_entry.contract.get_due_hours(excluded_entry.day_entry.day)
    excluded_entry.day_entry.save()
    TimesheetSubmissionFactory(
        period=(excluded_entry.day_entry.day, excluded_entry.day_entry.day + timedelta(days=1)),
        resource=excluded_entry.day_entry.resource,
    )
    response = admin_client.get(reverse('admin:core_timesheetsubmission_view_entries', args=[submission.pk]))

    expected_url = reverse('admin:core_taskentry_changelist') + f'?day_entry__timesheet_id={submission.pk}'
    assert response.url == expected_url

    response = admin_client.get(response.url)
    assert response.status_code == 200
    assert [obj.pk for obj in response.context['cl'].result_list] == [included_entry.pk]


@pytest.mark.parametrize(
    ('missing_field', 'data'),
    [
        pytest.param(
            'resource',
            {'period_0': '2026-11-01', 'period_1': '2026-11-30', 'closed': 'on'},
            id='missing-resource',
        ),
        pytest.param(
            'period',
            {'closed': 'on'},
            id='missing-period',
        ),
    ],
)
def test_timesheet_submission_add_reports_missing_required_fields(admin_client, missing_field, data):
    if missing_field != 'resource':
        data['resource'] = ResourceFactory().pk

    response = admin_client.post(reverse('admin:core_timesheetsubmission_add'), data)

    assert response.status_code == 200
    assert response.context['adminform'].form.errors[missing_field] == ['This field is required.']
    assert not TimesheetSubmission.objects.exists()


def test_task_entry_admin_delegates_other_lookups_to_model_admin():
    request = RequestFactory().get('/')
    task_entry_admin = TaskEntryAdmin(model=TaskEntry, admin_site=None)

    with patch.object(admin.ModelAdmin, 'lookup_allowed', return_value=False) as lookup_allowed:
        result = task_entry_admin.lookup_allowed('task__project', '1', request)

    assert result is False
    lookup_allowed.assert_called_once_with('task__project', '1', request)


def _day_entry_admin_form(user, data, instance=None):
    request = RequestFactory().post('/')
    request.user = user
    model_admin = DayEntryAdmin(DayEntry, admin.site)
    return model_admin.get_form(request, instance)(data=data, instance=instance)


def _day_entry_form_data(contract, day, **absence):
    return {
        'resource': contract.resource.pk,
        'contract': contract.pk,
        'day': day.isoformat(),
        'bank': 0,
        'leave_hours': 0,
        'special_leave_hours': 0,
        'rest_hours': 0,
        # calculated fields that only superusers can edit
        'day_hours': 0,
        'night_hours': 0,
        'travel_hours': 0,
        'on_call_hours': 0,
        'overtime_hours': 0,
        **absence,
    }


@pytest.fixture
def timesheet_manager(db):
    from testutils.permissions import add_permissions  # noqa: PLC0415

    user = ResourceFactory().user
    user.is_staff = True
    user.save()
    add_permissions(user, 'core.manage_any_timesheet')
    return user


USERS = (
    pytest.param('timesheet_manager', id='manager'),
    pytest.param('admin_user', id='superuser'),
)

ABSENCES = (
    pytest.param({'asked_holiday': 'on'}, id='holiday'),
    pytest.param({'leave_hours': 4}, id='leave'),
    pytest.param({'rest_hours': 4}, id='rest'),
)


@pytest.mark.parametrize('absence', ABSENCES)
@pytest.mark.parametrize('user_fixture', USERS)
def test_day_entry_admin_add_takes_due_hours_from_contract(user_fixture, absence, request):
    contract = ContractFactory(period=(date(2025, 8, 1), None))
    monday = date(2025, 8, 4)

    form = _day_entry_admin_form(
        request.getfixturevalue(user_fixture), _day_entry_form_data(contract, monday, **absence)
    )

    assert form.is_valid(), form.errors
    day_entry = form.save()
    assert day_entry.due_hours == contract.get_due_hours(monday) > 0
    assert day_entry.is_holiday is False


@pytest.mark.parametrize('absence', ABSENCES)
@pytest.mark.parametrize('user_fixture', USERS)
def test_day_entry_admin_add_rejects_absence_on_non_workday(user_fixture, absence, request):
    contract = ContractFactory(period=(date(2025, 8, 1), None))
    saturday = date(2025, 8, 2)

    form = _day_entry_admin_form(
        request.getfixturevalue(user_fixture), _day_entry_form_data(contract, saturday, **absence)
    )

    assert not form.is_valid()


@pytest.mark.parametrize('user_fixture', USERS)
def test_day_entry_admin_change_refreshes_stale_due_hours(user_fixture, request):
    contract = ContractFactory(period=(date(2025, 8, 1), None))
    monday = date(2025, 8, 4)
    day_entry = DayEntryFactory(resource=contract.resource, contract=contract, day=monday, due_hours=0)

    form = _day_entry_admin_form(
        request.getfixturevalue(user_fixture),
        _day_entry_form_data(contract, monday, leave_hours=4),
        instance=day_entry,
    )

    assert form.is_valid(), form.errors
    assert form.save().due_hours == contract.get_due_hours(monday)


@pytest.mark.parametrize('field', ('due_hours', 'is_holiday'))
def test_day_entry_admin_calculated_calendar_fields_are_read_only_for_superusers(field, admin_user):
    request = RequestFactory().get('/')
    request.user = admin_user

    assert field in DayEntryAdmin(DayEntry, admin.site).get_readonly_fields(request)
