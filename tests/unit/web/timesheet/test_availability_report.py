import pytest
from bs4 import BeautifulSoup
from django.urls import reverse
from freezegun import freeze_time
from testutils.date_utils import _dt
from testutils.factories import (
    ContractFactory,
    DayEntryFactory,
    ProjectFactory,
    ResourceFactory,
    SpecialLeaveReasonFactory,
    TaskFactory,
)
from testutils.web import _assert_homepage_content


@freeze_time('2025-08-10')
def test_availability_view_worked_sunday_has_no_holiday_marker(admin_client):
    resource = ResourceFactory()
    ContractFactory(resource=resource)
    DayEntryFactory(
        resource=resource,
        day=_dt('2025-08-03'),  # Sunday, weekly rest day
        is_holiday=True,
        day_hours=8,
    )

    response = admin_client.get(reverse('availability'))

    assert response.status_code == 200
    soup = BeautifulSoup(response.content, 'html.parser')
    table = soup.find('table', class_='report-table')
    data_rows = table.find('tbody').find_all('tr', class_='row-data')
    resource_row = next(
        row
        for row in data_rows
        if f'{resource.first_name} {resource.last_name}' in row.find('td', class_='row-header').get_text()
    )
    cell_data = [cell.get_text().strip() for cell in resource_row.find_all('td', class_='cell-data')]
    cell_by_day = dict(zip(range(1, len(cell_data) + 1), cell_data, strict=True))

    assert 'H' not in cell_data
    assert cell_by_day[3] == ''


@freeze_time('2025-08-10')
def test_availability_view_current_month(admin_client):
    resource = ResourceFactory()
    ContractFactory(resource=resource)
    DayEntryFactory(
        resource=resource,
        day=_dt('2025-08-22'),
        asked_holiday=True,
    )
    DayEntryFactory(
        resource=resource,
        day=_dt('2025-08-23'),
        leave_hours=3,
        special_leave_hours=3,
        special_leave_reason=SpecialLeaveReasonFactory(),
    )
    url = reverse('availability')
    response = admin_client.get(url)
    _assert_homepage_content(response)

    # Parse HTML with BeautifulSoup
    soup = BeautifulSoup(response.content, 'html.parser')

    # Assert title
    assert '<h1 class="title">Availability Report August 2025</h1>' in response.content.decode()

    # Find the report table
    table = soup.find('table', class_='report-table')
    assert table is not None, 'Report table not found'

    # Find all data rows (skip header row)
    tbody = table.find('tbody')
    assert tbody is not None, 'Table body not found'
    data_rows = tbody.find_all('tr', class_='row-data')
    assert len(data_rows) > 0, 'No data rows found in table'

    # Find the row for the resource (first cell should contain resource name)
    resource_row = None
    for row in data_rows:
        row_header = row.find('td', class_='row-header')
        if row_header and f'{resource.first_name} {resource.last_name}' in row_header.get_text():
            resource_row = row
            break

    assert resource_row is not None, f'Row for resource {resource.first_name} {resource.last_name} not found'

    # Get all cell data from the resource row
    cell_data = [cell.get_text().strip() for cell in resource_row.find_all('td', class_='cell-data')]

    # Assert that 'H' (holiday) appears in at least one cell
    assert 'H' in cell_data, 'Holiday indicator "H" not found in resource row cells'

    # Assert that 'L 3.00, SL 3.00' (leave and special leave) appears in at least one cell
    assert 'L 3.00, SL 3.00' in cell_data, 'Leave indicator "L 3.00, SL 3.00" not found in resource row cells'


@freeze_time('2025-10-17')
def test_availability_view_filtered_by_project(admin_client):
    project = ProjectFactory()
    resource = ResourceFactory()
    ContractFactory(resource=resource)
    TaskFactory(project=project, resource=resource)
    another_project = ProjectFactory()
    another_resource = ResourceFactory()
    ContractFactory(resource=another_resource)
    TaskFactory(project=another_project, resource=another_resource)
    DayEntryFactory(
        resource=resource,
        day=_dt('20251017'),
        asked_holiday=True,
    )
    DayEntryFactory(
        resource=another_resource,
        day=_dt('20251017'),
        leave_hours=3,
    )
    url = reverse('availability')
    response = admin_client.get(f'{url}?project={project.id}')
    _assert_homepage_content(response)
    assert response.status_code == 200
    content = response.content.decode()
    assert f'{resource.first_name} {resource.last_name}' in content
    assert f'{another_resource.first_name} {another_resource.last_name}' not in content
    assert 'H' in content
    assert 'L 3.00' not in content


@freeze_time('2025-08-22')
def test_availability_report_only_resources_with_contract(client):
    """Test that unprivileged user gets their own resource when project filter excludes them."""
    project = ProjectFactory()

    r_current = ResourceFactory()
    ContractFactory(resource=r_current)
    r_past = ResourceFactory()
    ContractFactory(resource=r_past, period=(_dt('2020-01-01'), _dt('2021-01-01')))
    r_future = ResourceFactory()
    ContractFactory(resource=r_future, period=(_dt('2025-09-01'), _dt('2026-01-01')))

    TaskFactory(project=project, resource=r_current)
    TaskFactory(project=project, resource=r_past, period=(_dt('20200101'), _dt('20201231')))
    TaskFactory(project=project, resource=r_future, period=(_dt('2025-09-01'), _dt('2026-01-01')))

    client.login(username=r_current.user.username, password=r_current.user._password)

    url = reverse('availability')
    response = client.get(f'{url}?project={project.id}')

    assert response.status_code == 200
    content = response.content.decode()

    assert f'{r_current.first_name} {r_current.last_name}' in content
    assert f'{r_past.first_name} {r_past.last_name}' not in content
    assert f'{r_future.first_name} {r_future.last_name}' not in content


@freeze_time('2025-08-22')
@pytest.mark.parametrize(
    'month, expected_result',
    [
        pytest.param('202509', 'Availability Report September 2025', id='next_month'),
        pytest.param('202507', 'Availability Report July 2025', id='previous_month'),
    ],
)
def test_availability_view_next_previous_month(admin_client, month, expected_result):
    response = admin_client.get(reverse('availability-report-month', args=[month]))
    _assert_homepage_content(response)
    assert response.status_code == 200
    assert f'<h1 class="title">{expected_result}</h1>' in response.content.decode()
