"""Invalid input in the HTML reports: a month that does not exist answers 404, an invalid filter is ignored."""

import io

import openpyxl
import pytest
from bs4 import BeautifulSoup
from django.contrib.auth import views as auth_views
from django.http import Http404
from django.urls import include, path, reverse
from testutils.date_utils import _dt
from testutils.factories import ContractFactory, ProjectFactory, TaskEntryFactory, TaskFactory

from krm3.web.views import AvailabilityReportView, ReportView, TaskReportView

# The project URLs as served in production. With KRM3_LOCAL_DEVELOPMENT the frontend catch-all
# answers any URL that matches nothing else, which would hide the 404.
urlpatterns = [
    path('be/', include('krm3.web.urls')),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
]


def _workbook_values(response) -> list[list[tuple]]:
    """Return the cell values of an exported workbook; its bytes also hold the time it was created."""
    workbook = openpyxl.load_workbook(io.BytesIO(response.content))
    return [list(sheet.values) for sheet in workbook.worksheets]


def _page(response) -> str:
    """Return the page without its CSRF tokens, which change at every request."""
    soup = BeautifulSoup(response.content, 'html.parser')
    for token in soup.find_all('input', attrs={'name': 'csrfmiddlewaretoken'}):
        token.decompose()
    return str(soup)


@pytest.mark.parametrize(
    'url',
    [
        pytest.param('/be/task/202513/', id='task-month-13'),
        pytest.param('/be/task/202500/', id='task-month-0'),
        pytest.param('/be/task_report/export/202513/', id='task-export-month-13'),
        pytest.param('/be/report/202513/', id='payslip-month-13'),
        pytest.param('/be/report/export/202513/', id='payslip-export-month-13'),
        pytest.param('/be/availability/june/', id='availability-month-name'),
        pytest.param('/be/availability/20256/', id='availability-month-one-digit'),
        pytest.param('/be/report/000101/', id='payslip-year-0001'),
        pytest.param('/be/report/999912/', id='payslip-year-9999'),
        pytest.param('/be/task/2025061/', id='task-too-many-digits'),
    ],
)
@pytest.mark.urls(__name__)
def test_invalid_month_answers_404(admin_client, url):
    response = admin_client.get(url)

    assert response.status_code == 404


@pytest.mark.parametrize(
    'view_class',
    [
        pytest.param(AvailabilityReportView, id='availability'),
        pytest.param(ReportView, id='payslip'),
        pytest.param(TaskReportView, id='task'),
    ],
)
@pytest.mark.parametrize(
    'month',
    [
        pytest.param('202513', id='month-13'),
        pytest.param('june', id='month-name'),
        pytest.param('000101', id='year-0001'),
        pytest.param('999912', id='year-9999'),
    ],
)
def test_base_context_raises_404_for_invalid_month(view_class, month):
    """The views do not rely on the URL patterns alone to reject a month."""
    view = view_class()
    view.month = month

    with pytest.raises(Http404):
        view._get_base_context()


class TestTaskReportInvalidFilters:
    @pytest.fixture(autouse=True)
    def setup_data(self):
        contract = ContractFactory()
        self.resource = contract.resource
        self.project = ProjectFactory(name='Filtered project')
        other_project = ProjectFactory(name='Other project')
        for day, project in ((_dt('2025-06-10'), self.project), (_dt('2025-06-11'), other_project)):
            task = TaskFactory(project=project, resource=self.resource, period=(_dt('2025-06-01'), _dt('2025-06-30')))
            TaskEntryFactory(task=task, resource=self.resource, day_shift_hours=8, day=day)

    @staticmethod
    def _report_without_filters(client) -> str:
        return _page(client.get(reverse('task-report-month', args=['202506'])))

    @pytest.mark.parametrize(
        'query',
        [
            pytest.param('project=abc', id='project-not-a-number'),
            pytest.param('resource=1.5', id='resource-decimal'),
            pytest.param('project=-1', id='project-negative'),
            pytest.param('project=0', id='project-zero'),
            pytest.param('project=abc&resource=xyz', id='both-invalid'),
        ],
    )
    def test_page_ignores_invalid_filters(self, admin_client, query):
        response = admin_client.get(reverse('task-report-month', args=['202506']) + f'?{query}')

        assert response.status_code == 200
        assert _page(response) == self._report_without_filters(admin_client)

    def test_page_keeps_valid_filter_and_ignores_invalid_one(self, admin_client):
        response = admin_client.get(
            reverse('task-report-month', args=['202506']) + f'?project={self.project.pk}&resource=abc'
        )

        assert response.status_code == 200
        assert response.context['selected_project'] == str(self.project.pk)
        assert response.context['selected_resource'] is None
        content = response.content.decode()
        assert 'Filtered project' in content
        assert 'Other project</td>' not in content

    @pytest.mark.parametrize(
        'query',
        [
            pytest.param('project=abc', id='project-not-a-number'),
            pytest.param('resource=1.5', id='resource-decimal'),
        ],
    )
    def test_export_ignores_invalid_filters(self, admin_client, query):
        url = reverse('export_task_report', args=['202506'])

        response = admin_client.get(f'{url}?{query}')

        assert response.status_code == 200
        assert _workbook_values(response) == _workbook_values(admin_client.get(url))

    def test_invalid_filter_is_not_passed_on_to_other_links(self, admin_client):
        response = admin_client.get(reverse('task-report-month', args=['202506']) + '?project=abc&resource=1.5')

        hrefs = [a['href'] for a in BeautifulSoup(response.content, 'html.parser').find_all('a', href=True)]
        assert not [href for href in hrefs if 'abc' in href or '1.5' in href]
        assert response.context['export_query'] == ''


@pytest.mark.parametrize(
    'project',
    [
        pytest.param('abc', id='not-a-number'),
        pytest.param('1.5', id='decimal'),
        pytest.param('-1', id='negative'),
        pytest.param('999999', id='unknown-project'),
    ],
)
def test_availability_report_ignores_invalid_project(admin_client, project):
    ProjectFactory()
    url = reverse('availability-report-month', args=['202506'])

    response = admin_client.get(f'{url}?project={project}')

    assert response.status_code == 200
    assert response.context['selected_project'] == ''
    assert _page(response) == _page(admin_client.get(url))
