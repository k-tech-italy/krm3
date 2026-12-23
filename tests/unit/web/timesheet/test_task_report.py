import datetime
import re

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from freezegun import freeze_time
from testutils.date_utils import _dt
from testutils.factories import ContractFactory, DayEntryFactory, ProjectFactory, TaskEntryFactory, TaskFactory
from testutils.web import _assert_homepage_content


@freeze_time('2025-08-22')
def test_task_report_view_current_month(admin_client):
    task = TaskFactory(contract=True)
    TaskEntryFactory(resource=task.resource, day_shift_hours=8, day=datetime.date.today(), task=task)
    url = reverse('task_report')
    response = admin_client.get(url)
    _assert_homepage_content(response)
    assert response.status_code == 200
    content = response.content.decode()
    assert '<h1 class="title">Task Report August 2025</h1>' in content


@freeze_time('2025-08-22')
@pytest.mark.parametrize(
    'month, expected_result',
    [
        pytest.param('202509', 'Task Report September 2025', id='next_month'),
        pytest.param('202507', 'Task Report July 2025', id='previous_month'),
    ],
)
def test_task_report_view_next_previous_month(admin_client, month, expected_result):
    response = admin_client.get(reverse('task-report-month', args=[month]))
    _assert_homepage_content(response)
    assert response.status_code == 200
    assert expected_result in response.content.decode()


@pytest.fixture
def task_report_page_data():
    contract = ContractFactory(period=(_dt('2020-01-01'), None))
    resource = contract.resource
    resource.first_name, resource.last_name = 'Page', 'Resource'
    resource.save()
    task = TaskFactory(
        title='Analysis',
        project=ProjectFactory(name='Page project'),
        resource=resource,
        period=(_dt('2025-06-01'), None),
    )
    TaskEntryFactory(resource=resource, day=_dt('2025-06-16'), task=task, day_shift_hours=6, night_shift_hours=2)
    DayEntryFactory(day=_dt('2025-06-17'), asked_holiday=True, resource=resource, contract=contract)
    return {'resource': resource, 'task': task}


@pytest.mark.django_db
def test_task_report_page_renders_task_and_summary_rows(admin_client, task_report_page_data):
    response = admin_client.get(reverse('task-report-month', args=['202506']))

    assert response.status_code == 200
    content = response.content.decode()
    assert str(task_report_page_data['task']) in content
    assert 'Total per day' in content
    assert 'Night shift' in content
    assert 'Absences' in content
    assert re.search(r'>\s*F\s*<', content)


@pytest.mark.django_db
def test_task_report_page_hides_absences_in_tasks_only_mode(admin_client, task_report_page_data):
    response = admin_client.get(reverse('task-report-month', args=['202506']), {'tasks_only': '1'})

    assert response.status_code == 200
    assert 'Absences' not in response.content.decode()


@pytest.mark.django_db
def test_task_report_page_honors_the_project_filter(admin_client, task_report_page_data):
    other_task = TaskFactory(
        title='Other',
        project=ProjectFactory(name='Other project'),
        resource=ContractFactory(period=(_dt('2020-01-01'), None)).resource,
        period=(_dt('2025-06-01'), None),
    )

    response = admin_client.get(
        reverse('task-report-month', args=['202506']),
        {'project': task_report_page_data['task'].project_id},
    )

    content = response.content.decode()
    assert str(task_report_page_data['task']) in content
    assert str(other_task) not in content


@pytest.mark.django_db
def test_task_report_page_marks_resources_without_tasks(admin_client, task_report_page_data):
    idle = ContractFactory(period=(_dt('2020-01-01'), None)).resource
    idle.first_name, idle.last_name = 'Idle', 'Resource'
    idle.save()

    response = admin_client.get(reverse('task-report-month', args=['202506']))

    assert response.status_code == 200
    assert 'No tasks assigned' in response.content.decode()


@pytest.mark.django_db
def test_task_report_page_shows_only_own_resource_without_permission(resource_client, task_report_page_data):
    ContractFactory(resource=resource_client._resource, period=(_dt('2020-01-01'), None))

    response = resource_client.get(
        reverse('task-report-month', args=['202506']),
        {'resource': task_report_page_data['resource'].pk},
    )

    assert response.status_code == 200
    content = response.content.decode()
    assert str(task_report_page_data['task']) not in content
    assert f'{resource_client._resource.last_name}' in content


@pytest.mark.django_db
def test_task_report_page_builds_filter_dropdowns_without_count_queries(admin_client, task_report_page_data):
    resource, task = task_report_page_data['resource'], task_report_page_data['task']
    TaskFactory(title='Analysis', project=task.project, resource=resource, period=(_dt('2025-06-01'), None))

    with CaptureQueriesContext(connection) as ctx:
        response = admin_client.get(reverse('task-report-month', args=['202506']))

    assert response.context['projects'] == {'': 'All (1)', str(task.project.pk): 'Page project'}
    assert response.context['resources'] == {'': 'All (1)', str(resource.pk): str(resource)}
    # duplicate titles count once
    assert response.context['tasks'] == {'': 'All (1)', 'Analysis': 'Analysis'}
    assert not [q['sql'] for q in ctx.captured_queries if 'COUNT(' in q['sql']]
